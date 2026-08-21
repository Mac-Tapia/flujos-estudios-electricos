"""Art. 9 y 12: formulación trazable de familias de alternativas."""

from __future__ import annotations

from typing import Any, Mapping

from .contracts import LONG_TERM_YEARS, PIDE_RUBRICS


def formulate_alternatives(
    *, diagnosis: Mapping[str, Any], market_projection: Mapping[str, Any]
) -> dict[str, Any]:
    """Formula opciones, sin inventar ubicación, costo ni especificaciones."""
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()

    def add(rubric: str, technology: str, year: int, reason: str, source: str) -> None:
        key = (rubric, technology, year)
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            {
                "rubric": rubric,
                "technology": technology,
                "horizon_year": year,
                "reason": reason,
                "source": source,
                "status": "requires_detailed_formulation",
                "missing_evidence": [
                    "location",
                    "technical_specifications",
                    "user_benefits",
                    "technical_simulation",
                    "efficient_costs",
                ],
            }
        )

    for issue in diagnosis.get("issues") or []:
        text = str(issue.get("violation") or "").lower()
        source = str(issue.get("study") or "diagnosis")
        year = 4
        if any(word in text for word in ("sobrecarg", "loading", "cargabilidad")):
            add("ampliacion_y_reforzamiento", "network_reinforcement", year, text, source)
        if any(word in text for word in ("tension", "voltaje", "voltage", "reactiv")):
            add("mejoramiento", "voltage_regulator_or_capacitor", year, text, source)
        if any(word in text for word in ("saidi", "saifi", "interrup", "confiabilidad")):
            add("mejoramiento", "recloser_or_sectionalizer", year, text, source)
        if any(word in text for word in ("obsolesc", "conserv", "vida util", "remodel")):
            add("remodelacion", "asset_replacement", year, text, source)
        if any(word in text for word in ("automat", "eficiencia", "smart")):
            add(
                "innovacion_tecnologica_y_eficiencia_energetica",
                "distribution_automation",
                year,
                text,
                source,
            )
        if any(word in text for word in ("seguridad", "accidente", "riesgo")):
            add(
                "seguridad_electrica_y_seguridad_de_suministro",
                "safety_mitigation",
                year,
                text,
                source,
            )

    projections = market_projection.get("records") or []
    for year in LONG_TERM_YEARS:
        current = sum(
            float(row.get("maximum_demand_mw") or 0)
            for row in projections
            if row.get("horizon_year") == year
        )
        base = sum(
            float(row.get("maximum_demand_mw") or 0)
            for row in projections
            if row.get("horizon_year") == 0
        )
        if current > base:
            add(
                "ampliacion_y_reforzamiento",
                "demand_growth_expansion",
                year,
                f"demanda proyectada {current:.6g} MW > base {base:.6g} MW",
                "market_projection",
            )
    coverage = {
        rubric: sum(1 for row in candidates if row["rubric"] == rubric) for rubric in PIDE_RUBRICS
    }
    return {
        "status": "complete" if candidates else "incomplete",
        "candidates": candidates,
        "rubric_coverage": coverage,
        "note": "Los candidatos no son proyectos hasta completar evidencia técnica y económica.",
    }
