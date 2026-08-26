from __future__ import annotations

from flujos.pide.economics import COST_COMPONENTS, DIRECT_INDIRECT_ITEMS, evaluate_pide_economics
from flujos.pide.portfolio import prioritize_projects
from flujos.pide.technical import evaluate_alternative_technical


def test_art_13_rejects_loading_145_before_economics() -> None:
    base = {
        "maximum_voltage_drop_pct": 5,
        "voltage_violations": 1,
        "maximum_loading_pct": 90,
        "overloaded_assets": 0,
        "saifi": 2,
        "saidi_h": 4,
    }
    alternative = {
        **base,
        "maximum_loading_pct": 145,
        "normal_case_converged": True,
        "contingency_case_converged": True,
        "voltage_compliant": True,
        "thermal_compliant": True,
        "protection_compliant": True,
        "safety_compliant": True,
    }
    result = evaluate_alternative_technical(base=base, alternative=alternative)
    assert result["status"] == "infeasible"
    assert "maximum_loading_limit" in result["failed_checks"]


def _economics(rate: float = 0.12) -> dict[str, object]:
    components = {key: 0.0 for key in COST_COMPONENTS}
    breakdown = {key: 0.0 for key in DIRECT_INDIRECT_ITEMS}
    components["proteccion_seccionamiento"] = 100
    breakdown["materials"] = 100
    return {
        "cost_components": components,
        "direct_indirect_breakdown": breakdown,
        "currency": "USD",
        "price_base_year": 2026,
        "cost_source": "cotización",
        "unit_cost_source_period": "2026",
        "annual_om": 2,
        "annual_loss_cost": 1,
        "annual_quality_cost": 1,
        "annual_benefit": 30,
        "discount_rate": rate,
        "life_years": 30,
        "users": 10,
        "demand_kw": 20,
        "energy_kwh": 1000,
        "network_km": 2,
    }


def test_art_14_requires_30_years_and_12_percent_and_calculates_bc() -> None:
    valid = evaluate_pide_economics(_economics())
    assert valid["status"] == "complete"
    assert valid["method"]["discount_rate"] == 0.12
    assert valid["method"]["life_years"] == 30
    assert valid["metrics"]["benefit_cost_ratio"] > 1
    invalid = evaluate_pide_economics(_economics(0.10))
    assert "discount_rate_art_79_lce" in invalid["invalid_fields"]


def _project(code: str, cost_per_kw: float, criteria: dict[str, float]) -> dict[str, object]:
    return {
        "code": code,
        "horizon_year": 4,
        "technical_evaluation": {"technically_feasible": True},
        "economic_evaluation": {
            "status": "complete",
            "profitability_acceptable": True,
            "metrics": {"investment_cost": 100, "cost_per_kw": cost_per_kw},
        },
        "priority_criteria": criteria,
    }


def test_art_15_2_orders_by_lower_unit_cost() -> None:
    projects = [_project("A", 10, {}), _project("B", 5, {})]
    result = prioritize_projects(projects, budgets={4: 1000})
    assert result["method"] == "15.2"
    assert [row["code"] for row in result["selected"]] == ["B", "A"]


def test_art_15_3_requires_explicit_weights() -> None:
    project = _project(
        "A", 10, {"demand_growth": 1, "quality_deficiency": 1, "end_of_life": 1, "condition": 1}
    )
    missing = prioritize_projects([project], budgets={4: 1000}, method="15.3")
    assert missing["status"] == "incomplete"
    weights = {
        "demand_growth": 0.25,
        "quality_deficiency": 0.25,
        "end_of_life": 0.25,
        "condition": 0.25,
    }
    valid = prioritize_projects([project], budgets={4: 1000}, method="15.3", weights=weights)
    assert valid["status"] == "complete" and valid["weights"] == weights
