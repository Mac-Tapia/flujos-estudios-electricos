"""Clasificación de proyectos de inversión: PIDE (distribución) y PIT (transmisión).

Definiciones (Perú):

- **PIDE** — Plan de Inversión en Distribución Eléctrica (criterios/metodología MINEM):
  tipología de proyectos de distribución: ampliación, refuerzo, mejoramiento.

- **PIT** — Plan de Inversiones de Transmisión (Osinergmin):
  conjunto de instalaciones de transmisión (líneas, transformadores, celdas,
  compensación) a poner en servicio en un periodo tarifario (p. ej. PIT 2025–2029).

Los estudios eléctricos del paquete alimentan indicadores que sustentan la
clasificación de **proyectos** (no solo obras unitarias). Ver docs/research.md.

Marcos regulatorios comparados y trazabilidad estudio→proyecto de inversión:
docs/bibliography.md #85-94.
"""

from __future__ import annotations

from typing import Any, Literal

from flujos.decision_layer.economics import (
    attach_economic_readiness,
    merge_economic_catalog,
)
from flujos.decision_layer.pide import (
    classify_pide,
    enrich_candidates_with_pide,
    suggest_implementation_year,
)
from flujos.decision_layer.pit import classify_pit, enrich_candidates_with_pit

PlanDomain = Literal["distribution", "transmission", "auto"]

# Estudios → plan(es) de inversión que deben usar sus resultados
STUDY_TO_INVESTMENT_PLAN: dict[str, tuple[str, ...]] = {
    "load_flow": ("PIDE", "PIT"),
    "short_circuit": ("PIDE", "PIT"),
    "reliability": ("PIDE", "PIT"),
    "stability": ("PIT",),
    "protection_coordination": ("PIDE", "PIT"),
    "network_planning_optimization": ("PIDE", "PIT"),
    "demand": ("PIDE",),
    "substation_siting": ("PIDE",),
    "load_transfer": ("PIDE",),
    "connection_assessment": ("PIDE",),
}

PLAN_DEFINITIONS: dict[str, dict[str, str]] = {
    "PIDE": {
        "name": "Plan de Inversión en Distribución Eléctrica",
        "scope": "Distribución",
        "authority": "MINEM (criterios y metodología de planificación)",
        "project_categories": "ampliación / refuerzo / mejoramiento",
    },
    "PIT": {
        "name": "Plan de Inversiones de Transmisión",
        "scope": "Transmisión (SST/SCT y SEIN según competencia)",
        "authority": "Osinergmin (aprobación y fiscalización del plan)",
        "project_categories": "línea / transformador / celda / compensación (+ naturaleza)",
    },
}


def resolve_domain(
    domain: PlanDomain = "auto",
    *,
    un_kv: float | None = None,
    is_new_connection: bool = False,
) -> Literal["distribution", "transmission"]:
    """Resuelve dominio de clasificación."""
    if domain in ("distribution", "transmission"):
        return domain
    if is_new_connection:
        return "distribution"
    if un_kv is not None and float(un_kv) >= 60.0:
        return "transmission"
    return "distribution"


def classify_project(
    *,
    action: str | None = None,
    domain: PlanDomain = "auto",
    un_kv: float | None = None,
    loading_pct: float | None = None,
    voltage_issue: bool = False,
    is_new_connection: bool = False,
    needs_new_branch: bool = False,
    reliability_issue: bool = False,
    element_hint: str | None = None,
) -> dict[str, Any]:
    """Clasifica un proyecto de inversión según PIDE o PIT."""
    resolved = resolve_domain(
        domain, un_kv=un_kv, is_new_connection=is_new_connection
    )
    if resolved == "transmission":
        pit = classify_pit(
            action=action,
            loading_pct=loading_pct,
            voltage_issue=voltage_issue,
            needs_new_branch=needs_new_branch,
            element_hint=element_hint,
        )
        return {
            "investment_plan": "PIT",
            "domain": "transmission",
            **pit,
        }

    pide = classify_pide(
        action=action,
        loading_pct=loading_pct,
        voltage_issue=voltage_issue,
        is_new_connection=is_new_connection,
        needs_new_branch=needs_new_branch,
        reliability_issue=reliability_issue,
    )
    return {
        "investment_plan": "PIDE",
        "domain": "distribution",
        "plan": "PIDE",
        **pide,
    }


def enrich_candidates_for_plans(
    candidates: list[dict[str, Any]],
    *,
    domain: PlanDomain = "auto",
    is_new_connection: bool = False,
    economic_catalog: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Enriquece candidatos con clasificación y gate económico PIDE/PIT.

    El catálogo económico es opcional y se une por ``(element, action)``. Si no
    se proporciona, el resultado queda explícitamente ``incomplete``; el
    ``investment_proxy`` heredado no se interpreta como dinero.
    """
    economic_candidates = (
        merge_economic_catalog(candidates, economic_catalog)
        if economic_catalog is not None
        else [attach_economic_readiness(candidate) for candidate in candidates]
    )
    resolved = resolve_domain(domain, is_new_connection=is_new_connection)
    if resolved == "transmission":
        return enrich_candidates_with_pit(economic_candidates)
    return enrich_candidates_with_pide(
        economic_candidates, is_new_connection=is_new_connection
    )


def plans_for_study(study: str) -> tuple[str, ...]:
    """Planes de inversión que deben consumir resultados de un estudio."""
    return STUDY_TO_INVESTMENT_PLAN.get(study, ("PIDE", "PIT"))


__all__ = [
    "PlanDomain",
    "STUDY_TO_INVESTMENT_PLAN",
    "PLAN_DEFINITIONS",
    "resolve_domain",
    "classify_project",
    "enrich_candidates_for_plans",
    "plans_for_study",
    "suggest_implementation_year",
]
