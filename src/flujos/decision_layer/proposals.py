"""Extracción de candidatos de refuerzo desde resultados de diagnóstico.

Sustento (cribado + espacio reducido de candidatos antes de MOEA/MCDM):
- Cribado por loading / violaciones → lista acotada de activos (práctica TEP/DEP).
- Tesis UFPR / UNESP / UNIOESTE: NSGA-II opera sobre componentes a instalar/reemplazar.
- SciELO Colombia (2023): operadores genéticos sobre reconfiguración / branch-exchange.
- Sankar & Chatterjee (2023), Huanca et al. (2024): cribado técnico-económico
  de candidatos previo a Pareto/TOPSIS en DEP/TEP (docs/bibliography.md #66-67).
Ver docs/bibliography.md § «Propuestas accionables (2015–2025)».
"""

from __future__ import annotations

import re
from typing import Any

# Tipos de intervención (acciones de planificación de corto plazo)
ACTION_UPRATE = "uprate"  # reconductorado / aumento de capacidad
ACTION_PARALLEL = "parallel"  # circuito paralelo
ACTION_REPLACE_TR = "replace_transformer"
ACTION_VOLTAGE_SUPPORT = "voltage_support"  # compensación / soporte (proxy)


def _parse_loading_from_violation(text: str) -> float | None:
    m = re.search(r"\(([+-]?\d+(?:\.\d+)?)%?\)", text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    m2 = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    if m2:
        try:
            return float(m2.group(1))
        except ValueError:
            return None
    return None


def _element_from_violation(text: str) -> str | None:
    # Patrones típicos de studies/*.py
    for pat in (
        r"en\s+(.+?):\s*",
        r"línea\s+sobrecargada:\s*(.+?)\s*\(",
        r"transformador\s+sobrecargado:\s*(.+?)\s*\(",
        r"en\s+(.+)$",
    ):
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            return m.group(1).strip().rstrip(":")
    return None


def _infer_action(cls: str | None, loading: float | None, source: str) -> str:
    c = (cls or "").lower()
    if "tr" in c or "transform" in (source or "").lower():
        return ACTION_REPLACE_TR
    if isinstance(loading, (int, float)) and loading >= 120:
        return ACTION_PARALLEL
    if "volt" in (source or "").lower() or "tensión" in (source or "").lower():
        return ACTION_VOLTAGE_SUPPORT
    return ACTION_UPRATE


def _severity(loading: float | None, flagged: bool, screen: float = 80.0) -> float:
    if isinstance(loading, (int, float)):
        return max(0.0, (float(loading) - float(screen)) / 20.0)
    return 1.0 if flagged else 0.5


def extract_reinforcement_candidates(
    consolidated_results: dict[str, Any],
    *,
    loading_threshold: float | None = None,
    max_per_scenario: int = 40,
) -> list[dict[str, Any]]:
    """
    Une candidatos de `network_planning` (candidate_reinforce) y violaciones
    de load_flow / planning en un catálogo de activos accionables.

    Umbrales de tensión/loading según `config/norms.yaml` (COES PR-08 / IEEE).
    """
    from flujos.norms import check_loading, check_voltage, load_norms

    norms = load_norms()
    if loading_threshold is None:
        loading_threshold = norms.planning_screen_threshold

    by_key: dict[str, dict[str, Any]] = {}
    scenarios = consolidated_results.get("scenarios") or {}

    for sc_name, studies in scenarios.items():
        if not isinstance(studies, dict):
            continue
        n_added = 0
        for study_name in (
            "network_planning_optimization",
            "load_flow",
            "short_circuit",
            "reliability",
            "stability",
            "protection_coordination",
        ):
            payload = studies.get(study_name) or {}
            if not isinstance(payload, dict):
                continue

            for rec in payload.get("records") or []:
                if not isinstance(rec, dict):
                    continue
                element = str(rec.get("element") or "").strip()
                if not element:
                    continue
                loading = rec.get("loading_pct")
                flagged = bool(rec.get("candidate_reinforce"))
                u_pu = rec.get("u_pu")
                voltage_issue = False
                if isinstance(u_pu, (int, float)) and float(u_pu) != 0.0:
                    voltage_issue = not check_voltage(float(u_pu), norms)["ok"]
                overload = False
                if isinstance(loading, (int, float)):
                    overload = (
                        float(loading) >= float(loading_threshold)
                        or not check_loading(
                            float(loading),
                            norms,
                            element_class=str(rec.get("class") or ""),
                        )["ok"]
                    )
                if not (flagged or overload or voltage_issue):
                    continue
                cls = str(rec.get("class") or "")
                action = (
                    ACTION_VOLTAGE_SUPPORT
                    if voltage_issue and not overload
                    else _infer_action(cls, loading if isinstance(loading, (int, float)) else None, study_name)
                )
                key = f"{element}|{action}"
                sev = _severity(
                    float(loading) if isinstance(loading, (int, float)) else None,
                    flagged or overload or voltage_issue,
                    screen=float(loading_threshold),
                )
                if voltage_issue:
                    assert isinstance(u_pu, (int, float))
                    sev = max(sev, abs(float(u_pu) - 1.0) * 10.0)
                prev = by_key.get(key)
                if prev is None or float(sev) > float(prev.get("severity") or 0):
                    by_key[key] = {
                        "element": element,
                        "class": cls or ("ElmTerm" if voltage_issue else "unknown"),
                        "action": action,
                        "loading_pct": loading,
                        "u_pu": u_pu,
                        "severity": float(sev),
                        "norm_profile": norms.key,
                        "scenarios": sorted(
                            set((prev or {}).get("scenarios", []) + [sc_name])
                        ),
                        "studies": sorted(
                            set((prev or {}).get("studies", []) + [study_name])
                        ),
                        "source": "records",
                    }
                n_added += 1
                if n_added >= max_per_scenario:
                    break

            for vtext in payload.get("violations") or []:
                text = str(vtext)
                element = _element_from_violation(text) or text[:80]
                loading = _parse_loading_from_violation(text)
                action = _infer_action(None, loading, text)
                key = f"{element}|{action}"
                sev = _severity(loading, True, screen=float(loading_threshold))
                prev = by_key.get(key)
                entry: dict[str, Any] = {
                    "element": element,
                    "class": "from_violation",
                    "action": action,
                    "loading_pct": loading,
                    "u_pu": None,
                    "severity": float(sev),
                    "norm_profile": norms.key,
                    "scenarios": sorted(
                        set((prev or {}).get("scenarios", []) + [sc_name])
                    ),
                    "studies": sorted(
                        set((prev or {}).get("studies", []) + [study_name])
                    ),
                    "source": "violations",
                    "violation_text": text,
                }
                if prev is None or entry["severity"] > float(prev.get("severity") or 0):
                    by_key[key] = entry

    candidates = sorted(
        by_key.values(),
        key=lambda c: (-float(c.get("severity") or 0), c.get("element") or ""),
    )
    for i, c in enumerate(candidates):
        c["id"] = i
        action_cost = {
            ACTION_UPRATE: 1.0,
            ACTION_PARALLEL: 1.6,
            ACTION_REPLACE_TR: 2.2,
            ACTION_VOLTAGE_SUPPORT: 0.8,
        }.get(str(c.get("action")), 1.0)
        proxy = float(action_cost * (1.0 + float(c.get("severity") or 0)))
        # Compatibilidad con optimizadores existentes. No es CAPEX ni moneda.
        c["investment_proxy"] = proxy
        c["optimization_cost_proxy"] = proxy
        c["investment_proxy_metadata"] = {
            "unit": "dimensionless",
            "is_monetary": False,
            "eligible_for_financial_metrics": False,
        }
        c.setdefault("norm_profile", norms.key)
    return candidates


__all__ = [
    "ACTION_UPRATE",
    "ACTION_PARALLEL",
    "ACTION_REPLACE_TR",
    "ACTION_VOLTAGE_SUPPORT",
    "extract_reinforcement_candidates",
]
