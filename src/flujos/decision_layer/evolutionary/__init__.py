"""Agentes evolutivos — NSGA-II (NumPy) para pesos y planes de refuerzo.

Sin MADRL / Gym / PettingZoo. Sin dependencia pymoo.

Sustento:
- Deb et al. (2002) NSGA-II.
- UFPR / UNESP / UNIOESTE: cromosoma = componentes a instalar/reemplazar.
- SciELO Colombia (2023): NSGA-II + mejora local en reconfiguración.
- MDPI Energies (2023): NSGA-II multi-periodo TEP.
- Ma et al. (2023) revisión NSGA-II actualizada; NSGA-II-TOPSIS en siting
  de infraestructura (docs/bibliography.md #60, #64).

Motor de selección (`_nsga2_select` + `_crowding_distance`) validado contra
el frente de Pareto analítico de ZDT1 (benchmark del propio Deb et al. 2002)
en tests/unit/test_mcdm_nsga2_validation.py.

Ver docs/bibliography.md.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from flujos.decision_layer.mcdm import pareto_front, weighted_sum
from flujos.decision_layer.proposals import extract_reinforcement_candidates


def _evaluate_weights(
    weight_vec: np.ndarray,
    criteria: list[str],
    scenario_scores: dict[str, dict[str, float]],
) -> np.ndarray:
    """
    Objetivos a minimizar:
      0) costo medio ponderado across escenarios
      1) costo máximo (peor escenario)
      2) entropía negativa de pesos (favorece diversidad → minimizar -H)
    """
    w = weight_vec / (weight_vec.sum() or 1.0)
    wdict = {c: float(w[i]) for i, c in enumerate(criteria)}
    costs = [weighted_sum(scenario_scores[s], wdict) for s in scenario_scores]
    if not costs:
        return np.array([1.0, 1.0, 0.0], dtype=float)
    mean_c = float(np.mean(costs))
    max_c = float(np.max(costs))
    p = w[w > 0]
    entropy = float(-(p * np.log(p + 1e-12)).sum())
    return np.array([mean_c, max_c, -entropy], dtype=float)


def _crowding_distance(objectives: np.ndarray, front: list[int]) -> np.ndarray:
    n_obj = objectives.shape[1]
    dist = np.zeros(len(front), dtype=float)
    if len(front) <= 2:
        dist[:] = np.inf
        return dist
    for m in range(n_obj):
        order = sorted(range(len(front)), key=lambda i: objectives[front[i], m])
        dist[order[0]] = np.inf
        dist[order[-1]] = np.inf
        vals = objectives[[front[i] for i in order], m]
        span = vals[-1] - vals[0]
        if span <= 1e-12:
            continue
        for k in range(1, len(order) - 1):
            dist[order[k]] += (vals[k + 1] - vals[k - 1]) / span
    return dist


def _nsga2_select(
    population: np.ndarray,
    objectives: np.ndarray,
    pop_size: int,
) -> np.ndarray:
    n = len(population)
    remaining = list(range(n))
    selected: list[int] = []
    while len(selected) < pop_size and remaining:
        pts = [objectives[i].tolist() for i in remaining]
        front_local = pareto_front(pts, minimize=True)
        front_idx = [remaining[i] for i in front_local]
        if len(selected) + len(front_idx) <= pop_size:
            selected.extend(front_idx)
            remaining = [i for i in remaining if i not in front_idx]
        else:
            crowd = _crowding_distance(objectives, front_idx)
            order = sorted(range(len(front_idx)), key=lambda i: crowd[i], reverse=True)
            need = pop_size - len(selected)
            selected.extend([front_idx[i] for i in order[:need]])
            break
    return population[selected]


def run_evolutionary_search(
    criteria_matrix: dict[str, Any],
    *,
    scenario_scores: dict[str, dict[str, float]] | None = None,
    criteria: list[str] | None = None,
    pop_size: int = 24,
    generations: int = 20,
    seed: int = 42,
    **kwargs: Any,
) -> dict[str, Any]:
    """
    NSGA-II sobre vectores de pesos de criterios.

    Devuelve frente no dominado y mejor individuo según suma ponderada media.
    """
    if scenario_scores is None:
        raise ValueError("run_evolutionary_search requiere scenario_scores")
    crit = criteria or sorted({c for row in scenario_scores.values() for c in row})
    n_c = len(crit)
    if n_c == 0 or not scenario_scores:
        return {
            "pareto_weights": [],
            "best_weights": {},
            "best_utility": 0.0,
            "ranking": [],
            "utilities": {},
        }

    rng = np.random.default_rng(seed)
    pop = rng.random((pop_size, n_c))
    pop = pop / pop.sum(axis=1, keepdims=True)

    for _ in range(generations):
        offspring = []
        for _ in range(pop_size):
            i, j = rng.choice(pop_size, size=2, replace=False)
            alpha = rng.random()
            child = alpha * pop[i] + (1 - alpha) * pop[j]
            child = child + rng.normal(0, 0.05, size=n_c)
            child = np.clip(child, 1e-6, None)
            child = child / child.sum()
            offspring.append(child)
        offspring_arr = np.asarray(offspring, dtype=float)
        combined = np.vstack([pop, offspring_arr])
        combined_objs = np.array(
            [_evaluate_weights(ind, crit, scenario_scores) for ind in combined],
            dtype=float,
        )
        pop = _nsga2_select(combined, combined_objs, pop_size)

    final_objs = np.array(
        [_evaluate_weights(ind, crit, scenario_scores) for ind in pop],
        dtype=float,
    )
    front = pareto_front(final_objs.tolist(), minimize=True)
    pareto_weights = [
        {c: float(pop[i][k]) for k, c in enumerate(crit)} for i in front
    ]

    best_idx = int(np.argmin(final_objs[:, 0]))
    best_w = {c: float(pop[best_idx][k]) for k, c in enumerate(crit)}
    utilities = {
        s: 1.0 - weighted_sum(scenario_scores[s], best_w) for s in scenario_scores
    }
    ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)

    return {
        "algorithm": "nsga2",
        "mode": "criterion_weights",
        "pareto_weights": pareto_weights,
        "best_weights": best_w,
        "best_utility": float(utilities[ranking[0]]) if ranking else 0.0,
        "ranking": ranking,
        "utilities": utilities,
        "n_pareto": len(front),
    }


def _evaluate_plan_mask(
    mask: np.ndarray,
    catalog: list[dict[str, Any]],
    max_interventions: int,
) -> np.ndarray:
    """
    Objetivos a minimizar (plan de refuerzo):
      0) inversión proxy
      1) severidad residual (no cubierta)
      2) penalización por exceso de intervenciones
    """
    inv = 0.0
    residual = 0.0
    n_sel = 0
    for i, take in enumerate(mask):
        sev = float(catalog[i].get("severity") or 0.0)
        cost = float(
            catalog[i].get("optimization_cost_proxy")
            or catalog[i].get("investment_proxy")
            or 1.0
        )
        if take >= 0.5:
            inv += cost
            n_sel += 1
        else:
            residual += sev
    over = max(0, n_sel - max_interventions) * 5.0
    return np.array([inv, residual, over], dtype=float)


def _local_improve_plan(
    mask: np.ndarray,
    catalog: list[dict[str, Any]],
    max_interventions: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Mejora local tipo literature (SciELO-CO): flip 1 bit hacia mejor residual/costo."""
    best = mask.copy()
    best_obj = _evaluate_plan_mask(best, catalog, max_interventions)
    n = len(mask)
    for _ in range(min(8, n)):
        trial = best.copy()
        j = int(rng.integers(0, n))
        trial[j] = 1 - trial[j]
        if trial.sum() == 0:
            continue
        obj = _evaluate_plan_mask(trial, catalog, max_interventions)
        # Dominancia simple vs best
        if all(obj[k] <= best_obj[k] for k in range(3)) and any(
            obj[k] < best_obj[k] for k in range(3)
        ):
            best, best_obj = trial, obj
    return best


def run_plan_search(
    consolidated_results: dict[str, Any],
    *,
    catalog: list[dict[str, Any]] | None = None,
    pop_size: int = 28,
    generations: int = 25,
    max_interventions: int = 6,
    seed: int = 42,
    local_improve: bool = True,
) -> dict[str, Any]:
    """
    NSGA-II sobre máscaras binarias de candidatos de refuerzo.

    Cada individuo = plan de intervenciones; salida = frente Pareto de planes.
    """
    catalog = catalog or extract_reinforcement_candidates(consolidated_results)
    n = len(catalog)
    if n == 0:
        return {
            "algorithm": "nsga2",
            "mode": "reinforcement_plans",
            "catalog_size": 0,
            "pareto_plans": [],
            "best_plan": None,
            "n_pareto": 0,
        }

    rng = np.random.default_rng(seed)
    # Población inicial: planes aleatorios con 1..max_interventions bits
    pop = np.zeros((pop_size, n), dtype=float)
    for i in range(pop_size):
        k = int(rng.integers(1, min(max_interventions, n) + 1))
        idxs = rng.choice(n, size=k, replace=False)
        pop[i, idxs] = 1.0

    for _ in range(generations):
        offspring = []
        for _ in range(pop_size):
            a, b = rng.choice(pop_size, size=2, replace=False)
            # Crossover uniforme (cromosoma binario de componentes)
            child = np.where(rng.random(n) < 0.5, pop[a], pop[b]).astype(float)
            # Mutación bit-flip
            flip = rng.random(n) < (1.0 / max(n, 1))
            child = np.where(flip, 1.0 - child, child)
            if child.sum() == 0:
                child[int(rng.integers(0, n))] = 1.0
            if local_improve:
                child = _local_improve_plan(child, catalog, max_interventions, rng)
            offspring.append(child)
        combined = np.vstack([pop, np.asarray(offspring, dtype=float)])
        objs = np.array(
            [_evaluate_plan_mask(ind, catalog, max_interventions) for ind in combined],
            dtype=float,
        )
        pop = _nsga2_select(combined, objs, pop_size)

    final_objs = np.array(
        [_evaluate_plan_mask(ind, catalog, max_interventions) for ind in pop],
        dtype=float,
    )
    front = pareto_front(final_objs.tolist(), minimize=True)

    def _plan_from_mask(mask: np.ndarray, obj: np.ndarray) -> dict[str, Any]:
        actions = []
        for i, take in enumerate(mask):
            if take < 0.5:
                continue
            c = catalog[i]
            actions.append(
                {
                    "element": c.get("element"),
                    "action": c.get("action"),
                    "class": c.get("class"),
                    "loading_pct": c.get("loading_pct"),
                    "severity": c.get("severity"),
                    "investment_proxy": c.get("investment_proxy"),
                    "optimization_cost_proxy": c.get(
                        "optimization_cost_proxy", c.get("investment_proxy")
                    ),
                    "scenarios": c.get("scenarios"),
                }
            )
        return {
            "actions": actions,
            "n_interventions": len(actions),
            "investment": float(obj[0]),
            "optimization_proxy_total": float(obj[0]),
            "investment_is_monetary": False,
            "residual_severity": float(obj[1]),
            "cardinality_penalty": float(obj[2]),
            "mask": [int(x) for x in mask.tolist()],
        }

    pareto_plans = [_plan_from_mask(pop[i], final_objs[i]) for i in front]
    # Mejor compromiso: minimiza residual + 0.3*inversión
    score = final_objs[:, 1] + 0.3 * final_objs[:, 0] + final_objs[:, 2]
    best_idx = int(np.argmin(score))
    best_plan = _plan_from_mask(pop[best_idx], final_objs[best_idx])

    return {
        "algorithm": "nsga2",
        "mode": "reinforcement_plans",
        "catalog_size": n,
        "pareto_plans": pareto_plans,
        "best_plan": best_plan,
        "n_pareto": len(front),
        "references": [
            "Deb et al. 2002 NSGA-II",
            "UFPR/UNESP binary component chromosomes",
            "SciELO-CO 2023 local improvement",
        ],
    }


__all__ = ["run_evolutionary_search", "run_plan_search"]
