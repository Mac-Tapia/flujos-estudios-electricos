"""Pruebas del cierre técnico offline de reevaluaciones PowerFactory."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from flujos.decision_layer.reevaluation import (
    assess_powerfactory_traceability,
    reevaluate_results,
)


def _block(study: str, scenario: str, *, violations: list[str] | None = None) -> dict:
    records: list[dict] = []
    summary: dict = {}
    if study == "load_flow":
        records = [
            {"element": "BUS-1", "class": "ElmTerm", "u_pu": 0.96},
            {"element": "LINE-1", "class": "ElmLne", "loading_pct": 95.0},
        ]
    elif study == "reliability":
        records = [{"element": "system", "ens": 12.0}]
        summary = {"state_ens_mwh": 12.0, "state_saidi_h": 2.0, "state_saifi": 1.0}
    return {
        "status": "success",
        "ok": True,
        "study": study,
        "scenario": scenario,
        "records": records,
        "violations": list(violations or []),
        "data_quality": {
            "complete": True,
            "records_total": len(records),
            "records_valid": len(records),
            "records_missing": 0,
        },
        "summary": summary,
    }


def _dataset(*, timestamp: str, violation: bool = True) -> dict:
    scenario = "BASE"
    return {
        "schema_version": 1,
        "project": "MV Distribution Network",
        "metadata": {
            "generated_at_utc": timestamp,
            "powerfactory_installation": "PowerFactory 2024 SP5",
            "settings_sha256": "settings-hash",
            "norms_sha256": "norms-hash",
        },
        "scenarios": {
            scenario: {
                "load_flow": _block(
                    "load_flow",
                    scenario,
                    violations=["sobrecarga LINE-1: 105.0 %"] if violation else [],
                ),
                "reliability": _block("reliability", scenario),
            }
        },
    }


def _improved_pair() -> tuple[dict, dict]:
    baseline = _dataset(timestamp="2026-08-09T10:00:00+00:00")
    alternative = _dataset(timestamp="2026-08-09T11:00:00+00:00", violation=False)
    load_records = alternative["scenarios"]["BASE"]["load_flow"]["records"]
    load_records[0]["u_pu"] = 0.99
    load_records[1]["loading_pct"] = 75.0
    reliability = alternative["scenarios"]["BASE"]["reliability"]["summary"]
    reliability["state_ens_mwh"] = 5.0
    reliability["state_saidi_h"] = 1.0
    return baseline, alternative


def test_improvement_is_only_eligible_for_human_technical_review() -> None:
    baseline, alternative = _improved_pair()
    result = reevaluate_results(
        baseline,
        alternative,
        required_studies=("load_flow", "reliability"),
    )

    assert result["status"] == "eligible_for_technical_review"
    assert result["powerfactory_reevaluated"] is True
    assert result["automatic_final_approval"] is False
    assert result["requires_human_technical_review"] is True
    assert result["summary"]["improvement_count"] >= 4
    assert result["summary"]["regression_count"] == 0


def test_any_regression_has_precedence_over_improvements() -> None:
    baseline, alternative = _improved_pair()
    alternative["scenarios"]["BASE"]["reliability"]["summary"]["state_saifi"] = 2.0
    alternative["scenarios"]["BASE"]["reliability"]["violations"] = [
        "nuevo incumplimiento SAIFI: 2.0"
    ]

    result = reevaluate_results(
        baseline,
        alternative,
        required_studies=("load_flow", "reliability"),
    )

    assert result["status"] == "regression"
    assert result["powerfactory_reevaluated"] is True
    assert any(row["indicator"] == "saifi" for row in result["regressions"])
    assert result["improvements"]


def test_violation_signatures_ignore_measurement_but_preserve_element_id() -> None:
    baseline = _dataset(timestamp="2026-08-09T10:00:00+00:00")
    alternative = _dataset(timestamp="2026-08-09T11:00:00+00:00")
    block = alternative["scenarios"]["BASE"]["load_flow"]
    block["violations"] = ["sobrecarga LINE-1: 110.0 %"]

    same_element = reevaluate_results(
        baseline,
        alternative,
        required_studies=("load_flow", "reliability"),
    )
    comparison = same_element["scenario_comparisons"]["BASE"]["load_flow"]
    assert comparison["introduced_violation_signatures"] == []
    assert comparison["resolved_violation_signatures"] == []

    block["violations"] = ["sobrecarga LINE-2: 110.0 %"]
    other_element = reevaluate_results(
        baseline,
        alternative,
        required_studies=("load_flow", "reliability"),
    )
    comparison = other_element["scenario_comparisons"]["BASE"]["load_flow"]
    assert comparison["introduced_violation_signatures"]
    assert comparison["resolved_violation_signatures"]


def test_equal_technical_results_are_no_improvement_when_runs_are_distinct() -> None:
    baseline = _dataset(timestamp="2026-08-09T10:00:00+00:00", violation=False)
    alternative = copy.deepcopy(baseline)
    alternative["metadata"]["generated_at_utc"] = "2026-08-09T11:00:00+00:00"

    result = reevaluate_results(
        baseline,
        alternative,
        required_studies=("load_flow", "reliability"),
    )

    assert result["status"] == "no_improvement"
    assert result["powerfactory_reevaluated"] is True
    assert result["summary"]["improvement_count"] == 0


def test_missing_or_partial_study_makes_result_incomplete() -> None:
    baseline, alternative = _improved_pair()
    partial = alternative["scenarios"]["BASE"]["reliability"]
    partial["status"] = "partial"
    partial["ok"] = False
    partial["data_quality"]["complete"] = False

    result = reevaluate_results(
        baseline,
        alternative,
        required_studies=("load_flow", "reliability", "short_circuit"),
    )

    assert result["status"] == "incomplete"
    assert result["powerfactory_reevaluated"] is False
    codes = {issue["code"] for issue in result["completeness"]["issues"]}
    assert "non_success_status" in codes
    assert "missing_study" in codes


def test_missing_directional_indicator_in_alternative_is_incomplete() -> None:
    baseline, alternative = _improved_pair()
    alternative["scenarios"]["BASE"]["reliability"]["summary"].pop("state_ens_mwh")

    result = reevaluate_results(
        baseline,
        alternative,
        required_studies=("load_flow", "reliability"),
    )

    assert result["status"] == "incomplete"
    assert any(
        issue["code"] == "technical_indicator_missing_in_alternative"
        and issue["detail"] == "ens_mwh"
        for issue in result["completeness"]["issues"]
    )


def test_offline_or_identical_datasets_are_not_powerfactory_reevaluated() -> None:
    baseline = _dataset(timestamp="2026-08-09T10:00:00+00:00")
    trace = assess_powerfactory_traceability(baseline)
    assert trace["sufficient"]

    identical = reevaluate_results(
        baseline,
        copy.deepcopy(baseline),
        required_studies=("load_flow", "reliability"),
    )
    assert identical["status"] == "incomplete"
    assert identical["powerfactory_reevaluated"] is False
    assert any(
        issue["code"] == "datasets_not_distinct"
        for issue in identical["completeness"]["issues"]
    )

    offline = copy.deepcopy(baseline)
    offline["metadata"].pop("powerfactory_installation")
    offline["provenance"] = {"fitness_kind": "offline_proxy"}
    assert not assess_powerfactory_traceability(offline)["sufficient"]


def test_cli_writes_hashes_and_never_approves(tmp_path: Path) -> None:
    from scripts.reevaluate_plan import main

    baseline, alternative = _improved_pair()
    baseline_path = tmp_path / "baseline.json"
    alternative_path = tmp_path / "alternative.json"
    output_path = tmp_path / "reevaluation.json"
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")
    alternative_path.write_text(json.dumps(alternative), encoding="utf-8")

    code = main(
        [
            str(baseline_path),
            str(alternative_path),
            "--studies",
            "load_flow",
            "reliability",
            "--output",
            str(output_path),
        ]
    )

    assert code == 0
    result = json.loads(output_path.read_text(encoding="utf-8"))
    expected_hash = hashlib.sha256(baseline_path.read_bytes()).hexdigest()
    assert result["provenance"]["baseline_sha256"] == expected_hash
    assert result["provenance"]["mutates_powerfactory_model"] is False
    assert result["automatic_final_approval"] is False
