"""Agentes generativos — propuestas accionables de planificación.

Patrón (literatura 2015–2025):
  cribado de activos sobrecargados/violados → muestreo de portafolios de
  intervenciones (reconductorado, paralelo, reemplazo TR, soporte de tensión)
  → filtro de factibilidad (presupuesto / cardinalidad) → ranking MCDM.

Refs.: UNESP (reconductorado + GD); UFPR (NSGA-II + componentes);
UNIOESTE (inversión vs confiabilidad); SciELO-CO (reconfiguración multiobjetivo).
Sin MADRL. Ver docs/bibliography.md.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from flujos.decision_layer.mcdm import weighted_sum
from flujos.decision_layer.proposals import extract_reinforcement_candidates


def _plan_objectives(
    mask: np.ndarray,
    catalog: list[dict[str, Any]],
) -> dict[str, Any]:
    """Objetivos proxy sin re-simular PF (evaluación offline post-diagnóstico)."""
    inv = 0.0
    covered = 0.0
    residual = 0.0
    actions: list[dict[str, Any]] = []
    for i, take in enumerate(mask):
        c = catalog[i]
        sev = float(c.get("severity") or 0.0)
        cost = float(
            c.get("optimization_cost_proxy") or c.get("investment_proxy") or 1.0
        )
        if take:
            inv += cost
            covered += sev
            actions.append(
                {
                    "element": c.get("element"),
                    "action": c.get("action"),
                    "class": c.get("class"),
                    "loading_pct": c.get("loading_pct"),
                    "severity": sev,
                    "investment_proxy": cost,
                    "optimization_cost_proxy": cost,
                    "scenarios": c.get("scenarios"),
                }
            )
        else:
            residual += sev
    n_sel = int(mask.sum())
    return {
        "investment": inv,
        "residual_severity": residual,
        "covered_severity": covered,
        "n_interventions": float(n_sel),
        "actions": actions,
    }


def generate_reinforcement_proposals(
    consolidated_results: dict[str, Any],
    *,
    n_candidates: int = 30,
    top_k: int = 8,
    max_interventions: int = 6,
    budget_factor: float = 0.45,
    seed: int = 42,
    catalog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Genera planes de refuerzo accionables a partir del diagnóstico exportado.

    Cada plan es un subconjunto de intervenciones sobre el catálogo cribado.
    """
    catalog = catalog or extract_reinforcement_candidates(consolidated_results)
    if not catalog:
        return {
            "catalog_size": 0,
            "proposals": [],
            "note": "Sin candidatos de refuerzo en el diagnóstico exportado.",
        }

    n = len(catalog)
    total_budget = sum(
        float(c.get("optimization_cost_proxy") or c.get("investment_proxy") or 1.0)
        for c in catalog
    )
    budget_cap = max(total_budget * budget_factor, 1.0)
    rng = np.random.default_rng(seed)

    # Sesgo: mayor probabilidad de seleccionar activos más severos
    sev = np.array([float(c.get("severity") or 0.0) + 0.05 for c in catalog], dtype=float)
    probs = sev / sev.sum()

    proposals: list[dict[str, Any]] = []
    seen: set[tuple[int, ...]] = set()

    for i in range(n_candidates):
        k = int(rng.integers(1, min(max_interventions, n) + 1))
        idxs = rng.choice(n, size=k, replace=False, p=probs)
        mask = np.zeros(n, dtype=int)
        mask[idxs] = 1
        key = tuple(mask.tolist())
        if key in seen:
            continue
        seen.add(key)
        objs = _plan_objectives(mask, catalog)
        feasible = (
            objs["investment"] <= budget_cap + 1e-9
            and objs["n_interventions"] <= max_interventions
        )
        # Utilidad: cubrir severidad con bajo costo
        utility = float(
            objs["covered_severity"] / (1.0 + objs["investment"])
            - 0.15 * objs["residual_severity"]
        )
        proposals.append(
            {
                "id": i,
                "feasible": feasible,
                "utility": utility,
                "mask": mask.tolist(),
                "investment": objs["investment"],
                "optimization_proxy_total": objs["investment"],
                "investment_is_monetary": False,
                "residual_severity": objs["residual_severity"],
                "covered_severity": objs["covered_severity"],
                "n_interventions": int(objs["n_interventions"]),
                "actions": objs["actions"],
                "rationale": (
                    f"Plan con {int(objs['n_interventions'])} intervenciones; "
                    f"cubre severidad {objs['covered_severity']:.2f} "
                    f"con inversión proxy {objs['investment']:.2f}."
                ),
            }
        )

    feasible_only = [p for p in proposals if p["feasible"]] or proposals
    feasible_only.sort(key=lambda p: p["utility"], reverse=True)
    top = feasible_only[: max(1, top_k)]
    for rank, p in enumerate(top, start=1):
        p["rank"] = rank
    return {
        "catalog_size": n,
        "budget_cap": budget_cap,
        "budget_cap_unit": "dimensionless_proxy",
        "monetary_budget_enforced": False,
        "max_interventions": max_interventions,
        "proposals": top,
        "method": "severity_biased_portfolio_sampling",
    }


def generate_candidates(
    criteria_matrix: dict[str, Any],
    *,
    scenario_scores: dict[str, dict[str, float]] | None = None,
    weights: dict[str, float] | None = None,
    criteria: list[str] | None = None,
    n_candidates: int = 20,
    top_k: int = 5,
    noise_scale: float = 0.08,
    seed: int = 42,
    consolidated_results: dict[str, Any] | None = None,
    **kwargs: Any,
) -> list[Any]:
    """
    API unificada:
    - Si hay consolidated_results → propuestas de refuerzo accionables.
    - Si no → fallback histórico (perturbación de pesos/scores).
    """
    if consolidated_results is not None:
        out = generate_reinforcement_proposals(
            consolidated_results,
            n_candidates=n_candidates,
            top_k=top_k,
            seed=seed,
        )
        return out.get("proposals") or []

    if scenario_scores is None:
        raise ValueError(
            "generate_candidates requiere consolidated_results o scenario_scores"
        )

    crit = criteria or sorted({c for row in scenario_scores.values() for c in row})
    if not crit or not scenario_scores:
        return []

    base_w = weights or {c: 1.0 for c in crit}
    total = sum(base_w.values()) or 1.0
    base_w = {c: base_w.get(c, 0.0) / total for c in crit}

    rng = np.random.default_rng(seed)
    candidates: list[dict[str, Any]] = []
    scenarios = list(scenario_scores.keys())
    for i in range(n_candidates):
        w_noise = rng.normal(0.0, noise_scale, size=len(crit))
        w_vec = np.array([base_w[c] for c in crit], dtype=float) + w_noise
        w_vec = np.clip(w_vec, 1e-6, None)
        w_vec = w_vec / w_vec.sum()
        wdict = {c: float(w_vec[k]) for k, c in enumerate(crit)}

        alt_scores: dict[str, dict[str, float]] = {}
        for s in scenarios:
            noisy = {
                c: float(
                    np.clip(
                        float(scenario_scores[s].get(c, 0.0))
                        + rng.normal(0.0, noise_scale),
                        0.0,
                        1.0,
                    )
                )
                for c in crit
            }
            alt_scores[s] = noisy

        base_costs = [weighted_sum(scenario_scores[s], base_w) for s in scenarios]
        alt_costs = [weighted_sum(alt_scores[s], wdict) for s in scenarios]
        base_mean = float(np.mean(base_costs)) if base_costs else 1.0
        alt_mean = float(np.mean(alt_costs)) if alt_costs else 1.0
        feasible = alt_mean <= base_mean * 1.25 + 1e-9
        utilities = {s: 1.0 - weighted_sum(alt_scores[s], wdict) for s in scenarios}
        ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)
        best_u = float(utilities[ranking[0]]) if ranking else 0.0
        candidates.append(
            {
                "id": i,
                "type": "weight_perturbation",
                "weights": wdict,
                "feasible": feasible,
                "mean_cost": alt_mean,
                "best_utility": best_u,
                "ranking": ranking,
                "utilities": utilities,
            }
        )

    feasible_only = [c for c in candidates if c["feasible"]] or candidates
    feasible_only.sort(key=lambda c: c["best_utility"], reverse=True)
    return feasible_only[: max(1, top_k)]


__all__ = [
    "generate_candidates",
    "generate_reinforcement_proposals",
]
