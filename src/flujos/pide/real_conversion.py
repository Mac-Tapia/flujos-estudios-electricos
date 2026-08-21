"""Conversión estricta del paquete CSV y resultados PowerFactory al contrato PIDE."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping

from flujos.contracts import file_sha256

from .contracts import LoadPoint, LongTermAlternative, MarketRecord, PIDEProject, PIDEStudyInput
from .economics import COST_COMPONENTS, DIRECT_INDIRECT_ITEMS


def _evidence(root: Path, relative: object) -> dict[str, Any]:
    path = root / str(relative or "")
    if not relative or not path.is_file():
        raise ValueError(f"No existe evidencia declarada: {relative}")
    if path.suffix.lower() == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping) or not payload:
            raise ValueError(f"Evidencia JSON vacía o inválida: {relative}")
        return {**payload, "evidence_file": str(path), "sha256": file_sha256(path)}
    return {"evidence_file": str(path), "sha256": file_sha256(path)}


def _study_results(data: Mapping[str, Any], pf: Mapping[str, Any]) -> dict[str, Any]:
    scenarios = data.get("scenarios") or []
    base = next(
        (
            row
            for row in scenarios
            if row.get("horizon_year") == 0 and row.get("operating_state") == "normal"
        ),
        None,
    )
    if base is None:
        raise ValueError("Debe existir un escenario base normal con horizonte 0")
    pf_scenarios = (pf.get("results") or {}).get("scenarios") or {}
    studies = pf_scenarios.get(str(base["pf_study_case"]))
    if not isinstance(studies, Mapping):
        raise ValueError("El resultado PowerFactory no contiene el escenario base declarado")
    contingencies = []
    for row in scenarios:
        if row.get("operating_state") == "contingency_n1":
            result = pf_scenarios.get(str(row["pf_study_case"]))
            if result:
                contingencies.append({"scenario": row["scenario_id"], "studies": result})
    losses = data.get("losses") or []
    return {
        **dict(studies),
        "contingency_analysis": {"status": "success", "records": contingencies},
        "technical_losses": [r for r in losses if r.get("loss_type") == "technical"],
        "nontechnical_losses": [r for r in losses if r.get("loss_type") == "nontechnical"],
        "asset_condition": data.get("assets") or [],
    }


def build_study_input_from_real_data(
    validated: Mapping[str, Any], *, data_dir: str | Path, powerfactory_result: Mapping[str, Any]
) -> PIDEStudyInput:
    """No imputa valores: exige paquete y ejecución completos."""
    if not validated.get("complete"):
        raise ValueError("El paquete de datos reales no está completo")
    if not powerfactory_result.get("complete"):
        raise ValueError("La ejecución PowerFactory no está completa")
    root = Path(data_dir)
    data = validated["data"]
    metadata = data["metadata"]
    if len(metadata) != 1:
        raise ValueError("metadata.csv debe contener exactamente una fila")
    meta = metadata[0]

    technical: dict[str, dict[str, Any]] = defaultdict(dict)
    for row in data["project_technical"]:
        technical[str(row["project_code"])][str(row["parameter"])] = {
            "value": row["value"],
            "unit": row["unit"],
            "technology": row["technology"],
            "source": row["source"],
        }
    schedules: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in data["project_schedule"]:
        schedules[str(row["project_code"])].append(dict(row))
    economics = {str(row["project_code"]): row for row in data["project_economics"]}
    costs: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in data["project_costs"]:
        costs[str(row["project_code"])].append(row)

    projects = []
    for row in data["projects"]:
        code = str(row["code"])
        if code not in economics or not costs[code] or not technical[code] or not schedules[code]:
            raise ValueError(
                f"Proyecto {code}: costos, economía, técnica y cronograma son obligatorios"
            )
        lines = costs[code]
        components = {key: 0.0 for key in COST_COMPONENTS}
        breakdown = {key: 0.0 for key in DIRECT_INDIRECT_ITEMS}
        for line in lines:
            amount = float(line["quantity"]) * float(line["unit_cost"])
            components[str(line["cost_component"])] += amount
            breakdown[str(line["cost_nature"])] += amount
        project_economics = economics[code]
        projects.append(
            PIDEProject(
                code=code,
                name=str(row["name"]),
                system_code=str(row["system_code"]),
                rubric=str(row["rubric"]),
                horizon_year=int(row["horizon_year"]),
                location={
                    key: row[key]
                    for key in (
                        "department",
                        "province",
                        "district",
                        "easting_m",
                        "northing_m",
                        "utm_zone",
                        "hemisphere",
                        "map_scale",
                    )
                },
                objective=str(row["objective"]),
                scope=str(row["scope"]),
                technical_specifications=technical[code],
                users=int(row["users"]),
                demand_kw=float(row["demand_kw"]),
                energy_kwh=float(row["energy_kwh"]),
                technical_evaluation=_evidence(root, row["technical_evidence_file"]),
                economic_inputs={
                    "cost_components": components,
                    "direct_indirect_breakdown": breakdown,
                    "currency": meta["currency"],
                    "price_base_year": meta["cost_base_year"],
                    "cost_source": "; ".join(sorted({str(item["source"]) for item in lines})),
                    "unit_cost_source_period": f"{min(item['source_date'] for item in lines)} / {max(item['source_date'] for item in lines)}",
                    "annual_om": project_economics["annual_om"],
                    "annual_loss_cost": project_economics["annual_loss_cost"],
                    "annual_quality_cost": project_economics["annual_quality_cost"],
                    "annual_benefit": project_economics["annual_benefit"],
                    "life_years": project_economics["life_years"],
                    "discount_rate": meta["discount_rate"],
                },
                schedule=tuple(schedules[code]),
                current_demand_vad_recognized=bool(row["current_demand_vad_recognized"]),
            )
        )

    alternatives = tuple(
        LongTermAlternative(
            code=str(row["code"]),
            name=str(row["name"]),
            system_code=str(row["system_code"]),
            rubric=str(row["rubric"]),
            horizon_year=int(row["horizon_year"]),
            users=int(row["users"]),
            demand_kw=float(row["demand_kw"]),
            energy_kwh=float(row["energy_kwh"]),
            mt_network_km=float(row["mt_network_km"]),
            sed_kva=float(row["sed_kva"]),
            bt_network_km=float(row["bt_network_km"]),
            preliminary_technical_evaluation=_evidence(root, row["technical_evidence_file"]),
            preliminary_economic_evaluation=_evidence(root, row["economic_evidence_file"]),
            user_benefits={"description": row["user_benefits"], "source": row["source"]},
        )
        for row in data["long_term_alternatives"]
    )

    return PIDEStudyInput(
        company=str(meta["company"]),
        base_year=int(meta["base_year"]),
        systems=tuple(data["systems"]),
        market_history=tuple(MarketRecord(**row) for row in data["market_history"]),
        load_points=tuple(LoadPoint(**row) for row in data["load_points"]),
        asset_inventory=tuple(data["assets"]),
        study_results=_study_results(data, powerfactory_result),
        long_term_alternatives=alternatives,
        projects=tuple(projects),
        available_budget_by_year={
            int(row["horizon_year"]): float(row["amount"]) for row in data["budgets"]
        },
        discount_rate=float(meta["discount_rate"]),
        currency=str(meta["currency"]),
        cost_base_year=int(meta["cost_base_year"]),
        cost_sources=tuple(sorted({str(row["source"]) for row in data["project_costs"]})),
        responsible=str(meta["responsible"]),
    )
