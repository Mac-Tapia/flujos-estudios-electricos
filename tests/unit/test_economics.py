"""Pruebas de la evaluación económica y del gate PIDE/PIT."""

from __future__ import annotations

from pathlib import Path

import pytest

from flujos.decision_layer import _collect_solution_proposals
from flujos.decision_layer.economics import (
    CATALOG_COLUMNS,
    EconomicInputs,
    assess_investment_readiness,
    attach_economic_readiness,
    evaluate_economics,
    load_economic_catalog,
    merge_economic_catalog,
    summarize_investment_readiness,
)
from flujos.decision_layer.investment_plans import enrich_candidates_for_plans


def _complete_inputs(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "capex": 100.0,
        "annual_opex": 10.0,
        "currency": "usd",
        "price_base_year": 2026,
        "horizon_years": 2,
        "discount_rate": 0.10,
        "annual_other_benefit": 15.0,
        "annual_ens_avoided_mwh": 5.0,
        "ens_value_per_mwh": 20.0,
        "cost_source": "Cotización C-001",
        "benefit_source": "Estudio ENS E-001",
    }
    data.update(overrides)
    return data


def test_complete_evaluation_calculates_ens_pv_and_npv() -> None:
    result = evaluate_economics(_complete_inputs())

    factor = (1 - 1.1**-2) / 0.1
    assert result["status"] == "complete"
    assert result["investment_ready"]
    assert result["missing_fields"] == []
    assert result["inputs"]["currency"] == "USD"
    assert result["metrics"]["annuity_factor"] == pytest.approx(factor)
    assert result["metrics"]["annual_ens_benefit"] == 100.0
    assert result["metrics"]["annual_total_benefit"] == 115.0
    assert result["metrics"]["present_value_costs"] == pytest.approx(
        100.0 + 10.0 * factor
    )
    assert result["metrics"]["net_present_value"] == pytest.approx(
        -100.0 + (115.0 - 10.0) * factor
    )
    assert result["method"]["proxy_used_as_money"] is False


def test_zero_discount_rate_uses_horizon_as_annuity_factor() -> None:
    result = evaluate_economics(
        _complete_inputs(
            horizon_years=5,
            discount_rate=0,
            annual_other_benefit=0,
            annual_ens_avoided_mwh=None,
            ens_value_per_mwh=None,
        )
    )

    assert result["status"] == "complete"
    assert result["metrics"]["annuity_factor"] == 5.0
    assert result["metrics"]["annual_total_benefit"] == 0.0
    assert result["metrics"]["net_present_value"] == -150.0


def test_proxy_alone_never_becomes_money() -> None:
    candidate = {"element": "L1", "action": "uprate", "investment_proxy": 999.0}
    attached = attach_economic_readiness(candidate)
    gate = attached["investment_readiness"]
    evaluation = attached["economic_evaluation"]

    assert gate["status"] == "incomplete"
    assert not gate["ready"]
    assert gate["optimization_proxy"] == {
        "value": 999.0,
        "unit": "dimensionless",
        "is_monetary": False,
        "eligible_for_financial_metrics": False,
    }
    assert evaluation["metrics"]["present_value_capex"] is None
    assert evaluation["metrics"]["net_present_value"] is None
    assert attached["optimization_cost_proxy"] == 999.0


def test_cost_pv_can_be_partial_but_npv_requires_benefit_amount() -> None:
    data = _complete_inputs(
        annual_other_benefit=None,
        annual_ens_avoided_mwh=None,
        ens_value_per_mwh=None,
        benefit_source=None,
    )
    result = evaluate_economics(data)

    assert result["status"] == "incomplete"
    assert "annual_other_benefit_or_ens_pair" in result["missing_fields"]
    assert "benefit_source" in result["missing_fields"]
    assert result["metrics"]["present_value_costs"] is not None
    assert result["metrics"]["present_value_benefits"] is None
    assert result["metrics"]["net_present_value"] is None


def test_calculated_npv_without_sources_stays_incomplete() -> None:
    result = evaluate_economics(
        _complete_inputs(cost_source=None, benefit_source="", price_base_year=None)
    )

    assert result["status"] == "incomplete"
    assert set(result["missing_fields"]) >= {
        "cost_source",
        "benefit_source",
        "price_base_year",
    }
    assert result["metrics"]["net_present_value"] is not None


def test_partial_ens_pair_is_not_silently_treated_as_zero() -> None:
    result = evaluate_economics(
        _complete_inputs(ens_value_per_mwh=None, annual_other_benefit=50.0)
    )

    assert result["status"] == "incomplete"
    assert "ens_value_per_mwh" in result["missing_fields"]
    assert result["metrics"]["net_present_value"] is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("capex", -1),
        ("annual_opex", -1),
        ("annual_other_benefit", -1),
        ("annual_ens_avoided_mwh", -1),
        ("ens_value_per_mwh", -1),
        ("horizon_years", 0),
        ("price_base_year", 0),
        ("discount_rate", -1),
    ],
)
def test_invalid_domains_are_rejected(field: str, value: object) -> None:
    result = evaluate_economics(_complete_inputs(**{field: value}))
    assert result["status"] == "invalid"
    assert not result["investment_ready"]
    assert field in result["invalid_fields"]
    assert result["metrics"]["net_present_value"] is None


@pytest.mark.parametrize(
    ("field", "value"),
    [("capex", "not-a-number"), ("annual_opex", True), ("discount_rate", "NaN")],
)
def test_non_numeric_non_finite_and_boolean_inputs_are_invalid(
    field: str, value: object
) -> None:
    result = evaluate_economics(_complete_inputs(**{field: value}))
    assert result["status"] == "invalid"
    assert field in result["invalid_fields"]


def test_dataclass_input_is_supported() -> None:
    result = evaluate_economics(EconomicInputs(**_complete_inputs()))
    assert result["status"] == "complete"


def test_non_finite_dataclass_is_rejected_too() -> None:
    result = evaluate_economics(EconomicInputs(capex=float("inf")))
    assert result["status"] == "invalid"
    assert result["invalid_fields"] == ["capex"]


def test_readiness_summary_has_invalid_precedence_and_does_not_aggregate() -> None:
    complete = {"economic_inputs": _complete_inputs()}
    incomplete = {"economic_inputs": {"capex": 10}, "investment_proxy": 2}
    invalid = {"economic_inputs": _complete_inputs(capex=-1)}

    empty = summarize_investment_readiness([])
    assert empty["status"] == "incomplete"
    assert empty["missing_fields"] == ["actions"]

    mixed = summarize_investment_readiness([complete, incomplete, invalid])
    assert mixed["status"] == "invalid"
    assert mixed["counts"] == {"complete": 1, "incomplete": 1, "invalid": 1}
    assert not mixed["monetary_aggregation_performed"]


def test_template_catalog_is_empty_and_has_exact_public_columns() -> None:
    path = (
        Path(__file__).parents[2]
        / "templates"
        / "digsilent_data"
        / "investment_cost_catalog.csv"
    )
    assert path.read_text(encoding="utf-8").strip().split(",") == list(
        CATALOG_COLUMNS
    )
    assert load_economic_catalog(path) == []


def test_catalog_load_merge_and_plan_enrichment(tmp_path: Path) -> None:
    path = tmp_path / "costs.csv"
    path.write_text(
        ",".join(CATALOG_COLUMNS)
        + "\n"
        + "P-01,L1,uprate,100,10,pen,2026,2,0.1,15,5,20,"
        "Cotización,Estudio ENS,Revisado\n",
        encoding="utf-8",
    )
    catalog = load_economic_catalog(path)
    candidate = {"element": "L1", "action": "uprate", "investment_proxy": 2.5}

    (merged,) = merge_economic_catalog([candidate], catalog)
    assert merged["economic_project_id"] == "P-01"
    assert merged["economic_evaluation"]["status"] == "complete"
    assert merged["economic_evaluation"]["inputs"]["currency"] == "PEN"
    assert merged["investment_proxy"] == 2.5

    (pide,) = enrich_candidates_for_plans(
        [candidate], domain="distribution", economic_catalog=catalog
    )
    assert pide["pide_category"] == "refuerzo"
    assert pide["investment_readiness"]["ready"]


def test_unmatched_catalog_candidate_remains_incomplete() -> None:
    candidate = {"element": "L2", "action": "parallel", "investment_proxy": 1.5}
    catalog = [
        {
            "element": "L1",
            "action": "uprate",
            "economic_inputs": _complete_inputs(),
        }
    ]
    (merged,) = merge_economic_catalog([candidate], catalog)
    assert merged["investment_readiness"]["status"] == "incomplete"
    assert merged["economic_evaluation"]["metrics"]["net_present_value"] is None


def test_duplicate_and_malformed_catalogs_are_rejected(tmp_path: Path) -> None:
    missing = tmp_path / "missing.csv"
    missing.write_text("element,capex\nL1,1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="action"):
        load_economic_catalog(missing)

    duplicate = tmp_path / "duplicate.csv"
    duplicate.write_text(
        "element,action\nL1,uprate\nL1,uprate\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="duplicada"):
        load_economic_catalog(duplicate)

    with pytest.raises(ValueError, match="duplicada"):
        merge_economic_catalog(
            [],
            [
                {"element": "L1", "action": "uprate"},
                {"element": "L1", "action": "uprate"},
            ],
        )


def test_solution_proposals_expose_the_economic_gate() -> None:
    candidate = {
        "element": "L1",
        "action": "uprate",
        "loading_pct": 95.0,
        "severity": 1.0,
        "investment_proxy": 2.0,
    }
    output = _collect_solution_proposals(
        {
            "generative": {
                "reinforcement_catalog": [candidate],
                "reinforcement_proposals": {
                    "catalog_size": 1,
                    "proposals": [
                        {
                            "investment": 2.0,
                            "actions": [
                                {
                                    "element": "L1",
                                    "action": "uprate",
                                    "investment_proxy": 2.0,
                                }
                            ],
                        }
                    ],
                },
            }
        },
        economic_catalog=[
            {
                "project_id": "P-01",
                "element": "L1",
                "action": "uprate",
                "economic_inputs": _complete_inputs(),
            }
        ],
    )

    assert output["investment_plans"]["readiness"]["status"] == "complete"
    proposal = output["top_generative_proposals"][0]
    assert proposal["investment_readiness"]["ready"]
    assert proposal["investment_semantics"]["investment_field_is_proxy"]
    assert proposal["actions"][0]["economic_evaluation"]["status"] == "complete"


def test_evolutionary_action_can_use_catalog_without_generative_catalog() -> None:
    output = _collect_solution_proposals(
        {
            "evolutionary": {
                "reinforcement_plans": {
                    "best_plan": {
                        "investment": 2.0,
                        "actions": [
                            {
                                "element": "L1",
                                "action": "uprate",
                                "investment_proxy": 2.0,
                            }
                        ],
                    }
                }
            }
        },
        economic_catalog=[
            {
                "element": "L1",
                "action": "uprate",
                "economic_inputs": _complete_inputs(),
            }
        ],
    )

    best = output["best_evolutionary_plan"]
    assert best["investment_readiness"]["status"] == "complete"
    assert best["actions"][0]["economic_evaluation"]["investment_ready"]


def test_direct_gate_reads_nested_inputs_not_proxy() -> None:
    candidate = {
        "investment_proxy": 1e9,
        "economic_inputs": _complete_inputs(capex=250.0),
    }
    gate = assess_investment_readiness(candidate)
    assert gate["ready"]
    assert gate["optimization_proxy"]["value"] == 1e9
    assert not gate["optimization_proxy"]["is_monetary"]
