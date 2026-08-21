"""Pruebas del flujo normativo PIDE (sin PowerFactory)."""

from __future__ import annotations

from pathlib import Path

import pytest

from flujos.pide.alternatives import formulate_alternatives
from flujos.pide.contracts import (
    LoadPoint,
    LongTermAlternative,
    MarketRecord,
    PIDEProject,
    PIDEStudyInput,
)
from flujos.pide.documents import (
    generate_a3_location_plan,
    generate_gantt,
    generate_integrated_report,
)
from flujos.pide.economics import COST_COMPONENTS, DIRECT_INDIRECT_ITEMS, evaluate_pide_economics
from flujos.pide.equipment_siting import optimize_recloser_siting, optimize_voltage_regulator_siting
from flujos.pide.market import build_load_density_grids, project_market
from flujos.pide.planner import build_pide_plan
from flujos.pide.reporting import build_format_rows, write_formats_workbook
from flujos.pide.technical import evaluate_alternative_technical


def _economic() -> dict[str, object]:
    components = {key: 0.0 for key in COST_COMPONENTS}
    components["proteccion_seccionamiento"] = 100.0
    breakdown = {key: 0.0 for key in DIRECT_INDIRECT_ITEMS}
    breakdown["materials"] = 100.0
    return {
        "cost_components": components,
        "direct_indirect_breakdown": breakdown,
        "currency": "USD",
        "price_base_year": 2026,
        "cost_source": "C-001",
        "unit_cost_source_period": "2025-2026",
        "annual_om": 2.0,
        "annual_loss_cost": 1.0,
        "annual_quality_cost": 1.0,
        "annual_benefit": 20.0,
        "discount_rate": 0.12,
        "life_years": 30,
    }


def _history() -> tuple[MarketRecord, ...]:
    return tuple(
        MarketRecord(
            year=year,
            system_code="S1",
            voltage_level="MT",
            consumption_sector="residential",
            market_type="regulated",
            energy_mwh=1000 + 50 * (year - 2017),
            maximum_demand_mw=1 + 0.05 * (year - 2017),
            source="commercial database",
        )
        for year in range(2017, 2027)
    )


def _project() -> PIDEProject:
    return PIDEProject(
        code="PR01",
        name="Reconectador A",
        system_code="S1",
        rubric="mejoramiento",
        horizon_year=4,
        location={"department": "Loreto", "province": "Maynas", "district": "Iquitos"},
        objective="Reducir interrupciones",
        scope="Instalar equipo",
        technical_specifications={"voltage_kv": 22.9},
        users=100,
        demand_kw=1000,
        energy_kwh=2_000_000,
        technical_evaluation={
            "technically_feasible": True,
            "priority_criteria": {
                "demand_growth": 0.4,
                "quality": 1.0,
                "asset_condition": 0.2,
                "safety": 0.2,
            },
        },
        economic_inputs=_economic(),
        schedule=({"activity": "installation", "month": 1},),
        current_demand_vad_recognized=False,
    )


def _study_input() -> PIDEStudyInput:
    return PIDEStudyInput(
        company="EDE",
        base_year=2026,
        systems=({"code": "S1", "name": "Sistema 1", "sector": 2},),
        market_history=_history(),
        load_points=(LoadPoint("L1", "S1", 500100, 9500100, 18, "S", 1.0, source="GIS"),),
        asset_inventory=(
            {
                "inventory_class": "protection_switching",
                "system_code": "S1",
                "source": "GIS",
                "quantity": 1,
                "length_km": 0,
                "capacity_kva": 0,
                "age_years": 4,
                "condition": "good",
                "standardized": True,
                "safety_status": "safe",
                "owner": "EDE",
            },
        ),
        study_results={
            key: {"status": "success", "records": [], "violations": []}
            for key in (
                "load_flow",
                "contingency_analysis",
                "mt_voltage",
                "bt_voltage",
                "active_reactive_profiles",
                "technical_losses",
                "nontechnical_losses",
                "reliability",
                "protection_coordination",
                "load_transfer",
                "asset_condition",
            )
        },
        long_term_alternatives=tuple(
            LongTermAlternative(
                code=f"ALT-{year}",
                name=f"Alternativa {year}",
                system_code="S1",
                rubric="ampliacion_y_reforzamiento",
                horizon_year=year,
                users=100,
                demand_kw=1000,
                energy_kwh=2_000_000,
                preliminary_technical_evaluation={"feasible": True},
                preliminary_economic_evaluation={"total_cost": 100},
                user_benefits={"new_users": 100},
            )
            for year in (4, 8, 12, 16, 20)
        ),
        projects=(_project(),),
        available_budget_by_year={4: 1000, 5: 1000, 6: 1000, 7: 1000},
        discount_rate=0.12,
        currency="USD",
        cost_base_year=2026,
        cost_sources=("C-001",),
        responsible="Engineer",
    )


def test_projection_has_every_year_zero_to_twenty() -> None:
    result = project_market(_history(), base_year=2026)
    assert result["status"] == "complete"
    assert {row["horizon_year"] for row in result["records"]} == set(range(21))


def test_formulation_covers_all_normative_rubrics_when_diagnosis_supports_them() -> None:
    issues = ["sobrecarga", "SAIDI alto", "obsolescencia", "automatización", "riesgo de seguridad"]
    diagnosis = {"issues": [{"study": "diagnosis", "violation": item} for item in issues]}
    market = project_market(_history(), base_year=2026)
    result = formulate_alternatives(diagnosis=diagnosis, market_projection=market)
    assert all(count > 0 for count in result["rubric_coverage"].values())
    assert all(row["status"] == "requires_detailed_formulation" for row in result["candidates"])


def test_density_uses_required_cells_and_thresholds() -> None:
    result = build_load_density_grids(_study_input().load_points)
    assert set(result["grids"]) == {"1000", "500", "250"}
    assert result["grids"]["1000"][0]["class"] == "media"
    assert result["grids"]["500"][0]["class"] == "muy_alta"


def test_economics_produces_annuity_npv_irr_and_unit_indicators() -> None:
    result = evaluate_pide_economics(
        {**_economic(), "users": 10, "demand_kw": 20, "energy_kwh": 30, "network_km": 2}
    )
    assert result["status"] == "complete"
    assert result["metrics"]["cost_per_kw"] == 5
    assert result["metrics"]["internal_rate_of_return"] is not None
    assert result["method"]["life_years"] == 30


def test_recloser_rejects_missing_coordination_and_selects_valid() -> None:
    base = {
        "element": "R1",
        "saifi_base": 2,
        "saifi_after": 1,
        "saidi_base_h": 4,
        "saidi_after_h": 2,
        "ens_base_mwh": 10,
        "ens_after_mwh": 5,
        "annualized_cost": 2,
        "interruption_cost_after": 3,
        "coordination_valid": True,
        "interrupting_capacity_valid": True,
    }
    bad = {**base, "element": "R2", "coordination_valid": False}
    result = optimize_recloser_siting([base, bad], max_devices=2, budget=10)
    assert result["selected"]["devices"] == ["R1"]
    assert result["status"] == "incomplete"


def test_regulator_requires_time_series_reverse_flow_and_volt_var() -> None:
    candidate = {
        "element": "V1",
        "rated_current_a": 100,
        "tap_range_pct": 10,
        "tap_step_pct": 0.625,
        "setpoint_pu": 1.0,
        "deadband_pu": 0.02,
        "annualized_cost": 2,
        "voltage_deviation_after": 0.01,
        "losses_after_mwh": 1,
        "tap_operations_year": 100,
        "all_scenarios_converged": True,
        "voltage_compliant": True,
        "thermal_compliant": True,
        "reverse_flow_checked": True,
        "volt_var_coordination_valid": True,
    }
    result = optimize_voltage_regulator_siting([candidate], max_devices=1, budget=10)
    assert result["status"] == "complete"
    assert result["selected"][0]["element"] == "V1"


def test_technical_gate_rejects_regression() -> None:
    base = {
        "maximum_voltage_drop_pct": 5,
        "voltage_violations": 1,
        "maximum_loading_pct": 80,
        "overloaded_assets": 0,
        "saifi": 1,
        "saidi_h": 2,
    }
    alternative = {
        **base,
        "saidi_h": 3,
        "normal_case_converged": True,
        "contingency_case_converged": True,
        "voltage_compliant": True,
        "thermal_compliant": True,
        "protection_compliant": True,
        "safety_compliant": True,
    }
    assert (
        evaluate_alternative_technical(base=base, alternative=alternative)["status"] == "infeasible"
    )


def test_full_plan_remains_incomplete_until_final_documents_exist(tmp_path: Path) -> None:
    plan = build_pide_plan(_study_input())
    assert plan["portfolio"]["selected"][0]["code"] == "PR01"
    assert plan["pide_evidence_complete"] is False
    assert "integrated_pdf" in plan["deliverables"]["missing"]
    rows = build_format_rows(plan)
    output = write_formats_workbook(rows, tmp_path / "pide.xlsx")
    assert output.is_file()
    from openpyxl import load_workbook

    assert len(load_workbook(output, read_only=True).sheetnames) == 15


def test_missing_ten_year_history_is_explicit() -> None:
    data = _study_input()
    incomplete = PIDEStudyInput(**{**data.__dict__, "market_history": data.market_history[-2:]})
    validation = incomplete.validate()
    assert validation["status"] == "incomplete"
    assert "market_history_10_years" in validation["errors"]


def test_required_pdf_documents_are_generated_only_with_real_inputs(tmp_path: Path) -> None:
    project = {**_project().__dict__}
    project["location"] = {
        **project["location"],
        "easting_m": 694000,
        "northing_m": 9585000,
        "utm_zone": 18,
        "hemisphere": "S",
        "map_scale": 25000,
    }
    project["economic_evaluation"] = evaluate_pide_economics(
        {
            **_economic(),
            "users": 100,
            "demand_kw": 1000,
            "energy_kwh": 2_000_000,
            "network_km": 0,
        }
    )
    assert generate_gantt(project, tmp_path / "gantt.pdf").is_file()
    assert generate_a3_location_plan(project, tmp_path / "a3.pdf").is_file()
    plan = build_pide_plan(_study_input())
    assert generate_integrated_report(plan, tmp_path / "report.pdf").is_file()

    no_coordinates = {**project, "location": {"department": "Loreto"}}
    with pytest.raises(ValueError, match="UTM"):
        generate_a3_location_plan(no_coordinates, tmp_path / "invalid.pdf")
