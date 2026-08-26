from __future__ import annotations

from flujos.decision_layer.pide_evidence import build_pide_evidence
from flujos.planning.economic_gate import economic_gate
from flujos.planning.scenario_engine import generate_scenarios
from flujos.planning.technical_gate import technical_gate
from flujos.studies.recloser_siting import reliability_sequence, verify_recloser_coordination
from flujos.studies.voltage_regulator_siting import summarize_time_series


def test_scenario_generation_is_reproducible_and_traceable() -> None:
    kwargs = {
        "years": [4],
        "source": "SCADA",
        "source_checksum": "abc",
        "failed_components": ["L1"],
    }
    first, second = generate_scenarios(**kwargs), generate_scenarios(**kwargs)
    assert [row.checksum for row in first] == [row.checksum for row in second]
    assert any(row.operating_state == "contingency_n1" for row in first)
    assert all(not row.errors() for row in first)


def test_recloser_reliability_sequence_and_coordination() -> None:
    result = reliability_sequence(
        {
            "customers_total": 100,
            "customers_interrupted": 100,
            "customers_restorable": 80,
            "failure_rate_per_year": 1,
            "isolation_time_h": 0.1,
            "reclosing_time_h": 0.01,
            "transfer_time_h": 0.1,
            "repair_time_h": 4,
            "load_mw": 1,
        }
    )
    assert 0 < result["saidi_h"] < 4
    coordination = verify_recloser_coordination(
        {
            "maximum_load_current_a": 100,
            "rated_current_a": 200,
            "interrupting_capacity_ka": 16,
            "maximum_fault_current_ka": 10,
            "minimum_fault_current_a": 500,
            "pickup_a": 200,
            "upstream_trip_s": 1.0,
            "recloser_trip_s": 0.6,
            "downstream_trip_s": 0.2,
            "fast_slow_sequence_valid": True,
        },
        minimum_margin_s=0.2,
    )
    assert coordination["valid"]


def test_regulator_time_series_checks_operations_and_reverse_flow() -> None:
    rows = [
        {
            "scenario": "S1",
            "hour": hour,
            "minimum_voltage_pu": 0.98,
            "maximum_voltage_pu": 1.02,
            "losses_mwh": 0.1,
            "tap_operations": 1,
            "loading_pct": 70,
            "converged": True,
            "reverse_flow": hour == 12,
        }
        for hour in range(24)
    ]
    result = summarize_time_series(
        rows, voltage_min_pu=0.95, voltage_max_pu=1.05, max_tap_operations_year=100
    )
    assert result["complete"] and result["reverse_flow_evaluated"]
    assert result["tap_operations_compliant"]


def test_gates_do_not_hide_regressions_or_missing_economics() -> None:
    technical = technical_gate(
        base={"saidi_h": 1},
        alternative={
            "saidi_h": 2,
            **{
                key: True
                for key in (
                    "power_flow",
                    "time_series_voltage",
                    "thermal_capacity",
                    "short_circuit",
                    "protection_coordination",
                    "n1_contingency",
                    "reliability",
                    "losses",
                    "quality_continuity",
                )
            },
        },
    )
    assert technical["status"] == "infeasible"
    assert economic_gate({})["economic_evaluation_complete"] is False


def test_pide_evidence_requires_every_item_and_human_approval() -> None:
    result = build_pide_evidence({})
    assert result["pide_evidence_complete"] is False
    assert result["requires_human_review"] is True
