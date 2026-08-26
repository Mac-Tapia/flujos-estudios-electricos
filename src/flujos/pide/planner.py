"""Orquestador normativo del estudio de largo plazo y cartera PIDE."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Mapping

from .alternatives import formulate_alternatives
from .contracts import LONG_TERM_YEARS, PIDEStudyInput
from .economics import evaluate_pide_economics
from .market import build_load_density_grids, project_market
from .portfolio import prioritize_projects
from .reporting import deliverables_manifest
from .technical import diagnose_systems, summarize_inventory


def build_pide_plan(
    data: PIDEStudyInput, *, priority_weights: Mapping[str, float] | None = None
) -> dict[str, Any]:
    validation = data.validate()
    market = project_market(data.market_history, base_year=data.base_year)
    density_by_year: dict[int, Any] = {}
    base_demand = sum(point.demand_mw for point in data.load_points)
    for year in (0, *LONG_TERM_YEARS):
        projected = [r for r in market["records"] if r["horizon_year"] == year]
        projected_demand = sum(float(r["maximum_demand_mw"]) for r in projected)
        multiplier = (
            projected_demand / base_demand if base_demand > 0 and projected_demand > 0 else 1.0
        )
        density_by_year[year] = build_load_density_grids(
            data.load_points, demand_multiplier=multiplier
        )
    inventory = summarize_inventory(data.asset_inventory)
    diagnosis = diagnose_systems(data.study_results)
    formulated = formulate_alternatives(diagnosis=diagnosis, market_projection=market)
    projects: list[dict[str, Any]] = []
    for project in data.projects:
        row = asdict(project)
        row["economic_evaluation"] = evaluate_pide_economics(
            {
                **project.economic_inputs,
                "users": project.users,
                "demand_kw": project.demand_kw,
                "energy_kwh": project.energy_kwh,
                "network_km": project.mt_network_km
                + project.bt_sp_network_km
                + project.bt_ap_network_km,
            }
        )
        row["priority_criteria"] = dict(project.technical_evaluation.get("priority_criteria") or {})
        projects.append(row)
    portfolio = prioritize_projects(
        projects,
        budgets=data.available_budget_by_year,
        weights=priority_weights,
    )
    section_status = {
        "input_validation": validation["status"],
        "market_analysis": market["status"],
        "load_density": "complete"
        if density_by_year and all(v["status"] == "complete" for v in density_by_year.values())
        else "incomplete",
        "asset_inventory": inventory["status"],
        "technical_diagnosis": diagnosis["status"],
        "alternative_formulation": formulated["status"],
        "project_evaluation": "complete"
        if projects and all(p["economic_evaluation"]["status"] == "complete" for p in projects)
        else "incomplete",
        "prioritization": portfolio["status"],
    }
    manifest = deliverables_manifest(
        formats_complete=False, projects=portfolio.get("selected") or []
    )
    complete = (
        all(value == "complete" for value in section_status.values())
        and manifest["status"] == "complete"
    )
    return {
        "status": "complete" if complete else "incomplete",
        "pide_evidence_complete": complete,
        "regulatory_approval": False,
        "requires_human_review": True,
        "company": data.company,
        "base_year": data.base_year,
        "long_term_horizon": list(range(0, 21)),
        "long_term_alternative_years": list(LONG_TERM_YEARS),
        "pide_detailed_years": [4, 5, 6, 7],
        "section_status": section_status,
        "validation": validation,
        "market": market,
        "load_density": density_by_year,
        "inventory": inventory,
        "diagnosis": diagnosis,
        "formulated_alternatives": formulated,
        "long_term_alternatives": [asdict(item) for item in data.long_term_alternatives],
        "evaluated_projects": projects,
        "portfolio": portfolio,
        "deliverables": manifest,
    }
