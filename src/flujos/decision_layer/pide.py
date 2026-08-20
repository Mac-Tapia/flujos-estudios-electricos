"""Clasificación PIDE de proyectos de distribución.

**PIDE** = Plan de Inversión en Distribución Eléctrica (criterios/metodología MINEM).
Naturaleza típica de proyectos:
- ampliación: expansión de red / servicio a nueva demanda (nuevos tramos, SE, acometidas).
- refuerzo: aumentar capacidad de activos existentes (sobrecarga térmica / contingencia).
- mejoramiento: calidad, tensión, confiabilidad, modernización sin foco en MW nuevos.

Para transmisión usar `pit.py` (**PIT** = Plan de Inversiones de Transmisión, Osinergmin).
Orquestación PIDE/PIT y mapeo a estudios: `investment_plans.py` y `docs/research.md`.

Mapea acciones técnicas (`proposals.py`) → categoría de proyecto PIDE + año sugerido.

Literatura comparada de planificación regulada / clasificación de inversión:
docs/bibliography.md #85-86, #92, #94.
"""

from __future__ import annotations

import re
from typing import Any

from flujos.decision_layer.proposals import (
    ACTION_PARALLEL,
    ACTION_REPLACE_TR,
    ACTION_UPRATE,
    ACTION_VOLTAGE_SUPPORT,
)
from flujos.norms import check_voltage

PIDE_AMPLIACION = "ampliacion"
PIDE_REFUERZO = "refuerzo"
PIDE_MEJORAMIENTO = "mejoramiento"

PIDE_LABELS = {
    PIDE_AMPLIACION: "Ampliación",
    PIDE_REFUERZO: "Refuerzo",
    PIDE_MEJORAMIENTO: "Mejoramiento",
}

# Acciones que implican obra de red nueva (mismo conjunto que `pit.py`, para que
# un candidato "new_line" no se clasifique distinto según el dominio).
NEW_BRANCH_ACTIONS = frozenset({"extension", "new_feeder", "new_line"})

_YEAR_RE = re.compile(r"(20\d{2})")


def classify_pide(
    *,
    action: str | None,
    loading_pct: float | None = None,
    voltage_issue: bool = False,
    is_new_connection: bool = False,
    needs_new_branch: bool = False,
    reliability_issue: bool = False,
) -> dict[str, Any]:
    """Clasifica una intervención según naturaleza PIDE."""
    act = (action or "").lower()

    if needs_new_branch or (is_new_connection and act in ({""} | NEW_BRANCH_ACTIONS)):
        cat = PIDE_AMPLIACION
        rationale = (
            "Nueva demanda / extensión de red para conectar la carga "
            "(naturaleza ampliación PIDE)."
        )
    elif act in {ACTION_UPRATE, ACTION_PARALLEL, ACTION_REPLACE_TR} or (
        isinstance(loading_pct, (int, float)) and float(loading_pct) >= 80
    ):
        cat = PIDE_REFUERZO
        rationale = (
            "Activo existente con sobrecarga o necesidad de capacidad adicional "
            "(naturaleza refuerzo PIDE)."
        )
    elif act == ACTION_VOLTAGE_SUPPORT or voltage_issue or reliability_issue:
        cat = PIDE_MEJORAMIENTO
        rationale = (
            "Problema de calidad de suministro (tensión/confiabilidad) "
            "(naturaleza mejoramiento PIDE)."
        )
    elif is_new_connection:
        # Conexión nueva sin obras claras → ampliación de servicio
        cat = PIDE_AMPLIACION
        rationale = "Solicitud de nueva carga; si requiere obras de red → ampliación."
    else:
        cat = PIDE_MEJORAMIENTO
        rationale = "Intervención residual clasificada como mejoramiento."

    return {
        "pide_category": cat,
        "pide_label": PIDE_LABELS[cat],
        "technical_action": action,
        "rationale": rationale,
    }


def suggest_implementation_year(
    problem_years: list[str | int],
    *,
    connection_year: str | int | None = None,
    lead_time_years: int = 0,
) -> dict[str, Any]:
    """
    Año de implementación sugerido = primer año con problema − lead_time
    (no anterior al año de conexión).
    """
    years = sorted({int(y) for y in problem_years if str(y).isdigit() or isinstance(y, int)})
    conn = int(connection_year) if connection_year not in (None, "") else None
    if not years:
        return {
            "implement_year": conn,
            "first_problem_year": None,
            "note": "Sin años con problema detectado; si se conecta, monitorear.",
        }
    first = years[0]
    impl = first - int(lead_time_years)
    if conn is not None:
        impl = max(impl, conn)
    return {
        "implement_year": impl,
        "first_problem_year": first,
        "problem_years": years,
        "note": (
            f"Implementar obras en {impl} (primer problema en {first}; "
            f"lead_time={lead_time_years} a)."
        ),
    }


def _has_reliability_origin(candidate: dict[str, Any]) -> bool:
    """
    True si el candidato proviene (también) de un estudio de confiabilidad.

    `proposals.extract_reinforcement_candidates` deja en `studies` la lista de
    estudios que originaron el candidato; "reliability" ahí es evidencia de un
    problema de calidad de suministro, no de capacidad.
    """
    studies = candidate.get("studies")
    if not isinstance(studies, (list, tuple, set)):
        return False
    return any("reliability" in str(s).lower() for s in studies)


def enrich_candidates_with_pide(
    candidates: list[dict[str, Any]],
    *,
    is_new_connection: bool = False,
) -> list[dict[str, Any]]:
    """
    Añade campos pide_* a candidatos de refuerzo.

    `is_new_connection` por defecto False (mismo default que
    `investment_plans.enrich_candidates_for_plans`): un catálogo de refuerzos
    del sistema existente no es, por sí solo, una solicitud de conexión nueva.
    `connection_assessment` lo pasa explícitamente en True.
    """
    out: list[dict[str, Any]] = []
    for c in candidates:
        action = str(c.get("action") or "")
        pide = classify_pide(
            action=action,
            loading_pct=c.get("loading_pct")
            if isinstance(c.get("loading_pct"), (int, float))
            else None,
            voltage_issue=isinstance(c.get("u_pu"), (int, float))
            and not check_voltage(float(c["u_pu"]))["ok"],
            is_new_connection=is_new_connection,
            needs_new_branch=action in NEW_BRANCH_ACTIONS,
            reliability_issue=_has_reliability_origin(c),
        )
        year_nums = [
            m.group(1)
            for s in (c.get("scenarios") or [])
            if (m := _YEAR_RE.search(str(s)))
        ]
        timing = suggest_implementation_year(year_nums)
        out.append({**c, **pide, **timing})
    return out


__all__ = [
    "PIDE_AMPLIACION",
    "PIDE_REFUERZO",
    "PIDE_MEJORAMIENTO",
    "PIDE_LABELS",
    "NEW_BRANCH_ACTIONS",
    "classify_pide",
    "suggest_implementation_year",
    "enrich_candidates_with_pide",
]
