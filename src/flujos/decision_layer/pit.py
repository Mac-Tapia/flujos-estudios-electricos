"""Clasificación PIT de proyectos de transmisión.

Plan de Inversiones de Transmisión (PIT) — Osinergmin:
conjunto de instalaciones de transmisión (líneas, transformadores de potencia,
celdas y equipos de compensación) a entrar en operación en un periodo tarifario
(p. ej. PIT 2025–2029). Ver docs/research.md.

Mapea acciones técnicas (`proposals.py`) → tipo de elemento PIT + naturaleza.

Normativa oficial y marcos comparados (Colombia UPME, Chile, Brasil, México):
docs/bibliography.md #85, #87-91.
"""

from __future__ import annotations

from typing import Any

from flujos.decision_layer.pide import NEW_BRANCH_ACTIONS
from flujos.decision_layer.proposals import (
    ACTION_PARALLEL,
    ACTION_REPLACE_TR,
    ACTION_UPRATE,
    ACTION_VOLTAGE_SUPPORT,
)
from flujos.norms import check_voltage

# Tipos de elemento reconocidos en el PIT (Osinergmin)
PIT_LINEA = "linea_transmision"
PIT_TRANSFORMADOR = "transformador"
PIT_CELDA = "celda"
PIT_COMPENSACION = "compensacion"
PIT_OTRO = "otro"

PIT_ELEMENT_LABELS = {
    PIT_LINEA: "Línea de transmisión",
    PIT_TRANSFORMADOR: "Transformador de potencia",
    PIT_CELDA: "Celda / bahía",
    PIT_COMPENSACION: "Compensación",
    PIT_OTRO: "Otro elemento de transmisión",
}

# Naturaleza del proyecto de inversión (análoga a categorías de planificación)
PIT_EXPANSION = "expansion"
PIT_REFUERZO = "refuerzo"
PIT_MODERNIZACION = "modernizacion"

PIT_NATURE_LABELS = {
    PIT_EXPANSION: "Expansión",
    PIT_REFUERZO: "Refuerzo",
    PIT_MODERNIZACION: "Modernización",
}


def classify_pit(
    *,
    action: str | None,
    loading_pct: float | None = None,
    voltage_issue: bool = False,
    needs_new_branch: bool = False,
    element_hint: str | None = None,
) -> dict[str, Any]:
    """Clasifica una intervención como proyecto/elemento del PIT."""
    act = (action or "").lower()
    hint = (element_hint or "").lower()

    if needs_new_branch or act in NEW_BRANCH_ACTIONS or "line" in hint:
        element = PIT_LINEA
        nature = PIT_EXPANSION if needs_new_branch else PIT_REFUERZO
        rationale = "Nueva o reforzada línea de transmisión (elemento PIT)."
    elif act == ACTION_REPLACE_TR or "tr" in hint or "transformer" in hint:
        element = PIT_TRANSFORMADOR
        nature = PIT_REFUERZO
        rationale = "Transformador de potencia / cambio o refuerzo (elemento PIT)."
    elif act in {ACTION_UPRATE, ACTION_PARALLEL} or (
        isinstance(loading_pct, (int, float)) and float(loading_pct) >= 80
    ):
        element = PIT_LINEA if "line" in hint else PIT_TRANSFORMADOR
        nature = PIT_REFUERZO
        rationale = "Capacidad insuficiente en activo existente → refuerzo PIT."
    elif act == ACTION_VOLTAGE_SUPPORT or voltage_issue or "compens" in hint:
        element = PIT_COMPENSACION
        nature = PIT_MODERNIZACION
        rationale = "Soporte de tensión / compensación reactiva (elemento PIT)."
    elif "celda" in hint or "bay" in hint:
        element = PIT_CELDA
        nature = PIT_EXPANSION if needs_new_branch else PIT_MODERNIZACION
        rationale = "Celda / bahía de transmisión (elemento PIT)."
    else:
        element = PIT_OTRO
        nature = PIT_MODERNIZACION
        rationale = "Intervención de transmisión residual clasificada en PIT."

    return {
        "plan": "PIT",
        "pit_element": element,
        "pit_element_label": PIT_ELEMENT_LABELS[element],
        "pit_nature": nature,
        "pit_nature_label": PIT_NATURE_LABELS[nature],
        "technical_action": action,
        "rationale": rationale,
    }


def enrich_candidates_with_pit(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Añade campos pit_* a candidatos de refuerzo (transmisión)."""
    out: list[dict[str, Any]] = []
    for c in candidates:
        pit = classify_pit(
            action=str(c.get("action") or ""),
            loading_pct=c.get("loading_pct")
            if isinstance(c.get("loading_pct"), (int, float))
            else None,
            voltage_issue=isinstance(c.get("u_pu"), (int, float))
            and not check_voltage(float(c["u_pu"]))["ok"],
            needs_new_branch=str(c.get("action") or "") in NEW_BRANCH_ACTIONS,
            element_hint=str(c.get("element") or c.get("element_type") or ""),
        )
        out.append({**c, **pit})
    return out


__all__ = [
    "PIT_LINEA",
    "PIT_TRANSFORMADOR",
    "PIT_CELDA",
    "PIT_COMPENSACION",
    "PIT_OTRO",
    "PIT_ELEMENT_LABELS",
    "PIT_EXPANSION",
    "PIT_REFUERZO",
    "PIT_MODERNIZACION",
    "PIT_NATURE_LABELS",
    "classify_pit",
    "enrich_candidates_with_pit",
]
