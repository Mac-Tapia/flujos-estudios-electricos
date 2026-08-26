"""Matriz de evidencia regulatoria por proyecto, sin autoaprobación."""

from __future__ import annotations

from typing import Any, Mapping

EVIDENCE_FIELDS = {
    "network_data_complete": "Datos de red completos",
    "demand_projection_complete": "Proyección de demanda",
    "alternatives_compared": "Alternativas comparadas",
    "electrical_validation_complete": "Validación eléctrica",
    "reliability_complete": "Confiabilidad",
    "protection_coordination_complete": "Coordinación de protección",
    "costs_supported": "Costos sustentados",
    "economic_evaluation_complete": "Evaluación económica",
    "schedule_complete": "Cronograma",
}


def build_pide_evidence(project: Mapping[str, Any]) -> dict[str, Any]:
    matrix = [
        {
            "evidence": label,
            "key": key,
            "status": "complete" if project.get(key) is True else "incomplete",
        }
        for key, label in EVIDENCE_FIELDS.items()
    ]
    human = str(project.get("human_review_status") or "pending")
    matrix.append({"evidence": "Revisión humana", "key": "human_review_status", "status": human})
    mandatory = (
        "problem",
        "affected_installation",
        "current_demand",
        "projected_demand",
        "necessary_year",
        "without_project",
        "technical_alternatives",
        "selected_solution",
        "technical_justification",
        "quality_reliability_impact",
        "capex",
        "opex",
        "npv",
        "benefit_cost_ratio",
        "equivalent_annual_cost",
        "schedule",
        "risks",
        "price_sources",
        "scenarios",
        "base_results",
        "alternative_results",
        "pide_category",
        "supporting_files_checksums",
    )
    missing = [key for key in mandatory if project.get(key) in (None, "", [], {})]
    complete = (
        not missing
        and all(row["status"] == "complete" for row in matrix[:-1])
        and human == "approved"
    )
    return {
        "pide_evidence_complete": complete,
        "requires_human_review": human != "approved",
        "regulatory_approval": False,
        "matrix": matrix,
        "missing": missing,
        "warning": "Clasificación propuesta sujeta a revisión regulatoria y profesional.",
    }
