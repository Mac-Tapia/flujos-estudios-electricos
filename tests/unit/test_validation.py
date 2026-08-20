"""Regresión contra referencias conocidas."""

import pytest

from flujos.utils.validation import (
    ReferenceNotApproved,
    compare_to_baseline,
    load_reference,
    reference_readiness,
)


def _payload(records):
    return {"scenarios": {"BASE": {"load_flow": {"records": records}}}}


def test_baseline_accepts_small_absolute_and_relative_delta():
    baseline = _payload([{"element": "B1", "u_pu": 1.0, "loading_pct": 10_000.0}])
    actual = _payload([{"element": "B1", "u_pu": 1.0005, "loading_pct": 10_000.5}])
    result = compare_to_baseline(actual, baseline, tolerance=1e-3, relative_tolerance=1e-4)
    assert result["ok"] is True


def test_baseline_reports_missing_unexpected_and_mismatch():
    baseline = _payload(
        [
            {"element": "B1", "u_pu": 1.0},
            {"element": "B2", "u_pu": 1.0},
        ]
    )
    actual = _payload(
        [
            {"element": "B1", "u_pu": 0.9},
            {"element": "B3", "u_pu": 1.0},
        ]
    )
    result = compare_to_baseline(actual, baseline)
    assert result["ok"] is False
    assert result["n_mismatches"] == 1
    assert result["n_missing"] == 1
    assert result["n_unexpected"] == 1


def test_duplicate_element_keys_invalidate_comparison():
    records = [{"element": "B1", "u_pu": 1.0}, {"element": "B1", "u_pu": 1.0}]
    result = compare_to_baseline(_payload(records), _payload([records[0]]))
    assert result["ok"] is False
    assert result["n_duplicate_keys"] == 1


def _reference(status: str = "captured_unreviewed"):
    return {
        "schema_version": 1,
        "reference_status": status,
        "project": "MV Distribution Network",
        "metadata": {
            "generated_at_utc": "2026-08-09T00:00:00+00:00",
            "python_version": "3.11",
            "norms_sha256": "abc",
        },
        "scenarios": {"Base": {"load_flow": {"records": []}}},
    }


def test_unreviewed_capture_is_not_an_approved_golden(tmp_path):
    payload = _reference()
    readiness = reference_readiness(payload, expected_project="MV Distribution Network")
    assert readiness["structurally_valid"] is True
    assert readiness["approved"] is False
    path = tmp_path / "golden.json"
    path.write_text(__import__("json").dumps(payload), encoding="utf-8")
    with pytest.raises(ReferenceNotApproved):
        load_reference(path, require_approved=True, expected_project="MV Distribution Network")


def test_approved_golden_requires_technical_review():
    payload = _reference("approved")
    readiness = reference_readiness(payload)
    assert readiness["ok"] is False
    assert "technical_review" in readiness["missing_or_invalid"]
    payload["technical_review"] = {
        "reviewer": "Ingeniero revisor",
        "reviewed_at_utc": "2026-08-09T00:10:00+00:00",
        "note": "Resultados revisados contra el caso base.",
    }
    assert reference_readiness(payload)["ok"] is True
