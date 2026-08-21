"""Orquestador de planificación multianual por etapas y estados separados."""

from __future__ import annotations

from typing import Any, Callable, Mapping

from flujos.decision_layer.pide_evidence import build_pide_evidence

from .contracts import PlanningInput, PlanningResult
from .portfolio import optimize_portfolio
from .scenario_engine import generate_scenarios


def run_integrated_planning(
    data: PlanningInput,
    *,
    candidate_generators: Mapping[
        str, Callable[[PlanningInput, tuple[Any, ...]], list[dict[str, Any]]]
    ],
    validators: Mapping[str, Callable[[dict[str, Any]], dict[str, Any]]],
    budgets: Mapping[int, float],
) -> PlanningResult:
    validation = data.validate()
    if not validation["complete"]:
        return PlanningResult(details={"input_validation": validation})
    years = sorted(budgets)
    scenarios = generate_scenarios(
        years=years,
        source="planning_input",
        source_checksum=";".join(sorted(data.source_checksums.values())),
        failed_components=(str(row["element"]) for row in data.failure_data if row.get("element")),
    )
    works = []
    catalogue = (
        "reconductoring",
        "parallel_circuit",
        "new_feeder",
        "transformer_replacement",
        "new_substation",
        "recloser",
        "remote_sectionalizer",
        "voltage_regulator",
        "capacitor",
        "reactive_compensation",
        "load_transfer",
        "automation",
        "protection_reinforcement",
    )
    for technology, generator in candidate_generators.items():
        if technology not in catalogue:
            raise ValueError(f"Tecnología fuera del catálogo: {technology}")
        for candidate in generator(data, scenarios):
            validated = validators[technology](candidate)
            works.append({**candidate, **validated, "technology": technology})
    portfolio = optimize_portfolio(works, budgets=budgets)
    evidence = [build_pide_evidence(project) for project in portfolio["selected"]]
    screening = bool(works)
    optimization = bool(portfolio["selected"])
    technical = optimization and all(
        item.get("technical_validation_complete") is True for item in portfolio["selected"]
    )
    economic = optimization and all(
        item.get("economic_evaluation_complete") is True for item in portfolio["selected"]
    )
    pide = bool(evidence) and all(item["pide_evidence_complete"] for item in evidence)
    return PlanningResult(
        screening_complete=screening,
        optimization_complete=optimization,
        technical_validation_complete=technical,
        economic_evaluation_complete=economic,
        pide_evidence_complete=pide,
        requires_human_review=True,
        status="eligible_for_technical_review" if technical and economic else "incomplete",
        details={
            "input_validation": validation,
            "scenarios": scenarios,
            "catalogue": catalogue,
            "candidates": works,
            "portfolio": portfolio,
            "pide_evidence": evidence,
        },
    )
