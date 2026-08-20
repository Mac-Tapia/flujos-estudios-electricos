"""Pruebas del contrato común de resultados."""

from flujos.contracts import StudyStatus, file_sha256, infer_status, normalize_study_result
from flujos.decision_layer import _raw_cost


def test_normalize_legacy_success_is_backward_compatible():
    result = normalize_study_result(
        {"ok": True, "records": [{"element": "B1"}]},
        study="load_flow",
        scenario="2026",
    )
    assert result["ok"] is True
    assert result["status"] == StudyStatus.SUCCESS.value
    assert result["data_quality"]["records_valid"] == 1
    assert result["metadata"]["python_version"]


def test_error_cannot_be_normalized_as_success():
    result = normalize_study_result(
        {"ok": True, "error": "solver failed"},
        study="load_flow",
        scenario="2026",
    )
    assert result["ok"] is False
    assert result["status"] == StudyStatus.FAILED.value
    assert result["error_detail"]["detail"] == "solver failed"


def test_partial_data_is_not_success():
    payload = {"ok": True, "data_quality": {"complete": False}}
    assert infer_status(payload) is StudyStatus.PARTIAL


def test_explicit_not_available_is_preserved():
    result = normalize_study_result(
        {"status": "not_available", "message": "license missing"},
        study="stability",
        scenario="base",
    )
    assert result["status"] == StudyStatus.NOT_AVAILABLE.value
    assert result["ok"] is False


def test_legacy_warning_and_missing_data_are_partial():
    assert infer_status({"status": "warning", "ok": True}) is StudyStatus.PARTIAL
    assert infer_status({"status": "missing_data", "ok": True}) is StudyStatus.PARTIAL


def test_unknown_explicit_status_is_never_promoted_to_success():
    result = normalize_study_result(
        {"status": "vendor_specific_state", "ok": True},
        study="reliability",
        scenario="base",
    )
    assert result["status"] == StudyStatus.PARTIAL.value
    assert result["ok"] is False


def test_explicit_success_cannot_override_incomplete_quality_or_error():
    assert infer_status(
        {"status": "success", "ok": True, "data_quality": {"complete": False}}
    ) is StudyStatus.PARTIAL
    assert infer_status(
        {"status": "success", "ok": True, "error": "solver failed"}
    ) is StudyStatus.FAILED


def test_decision_cost_distinguishes_partial_from_failure():
    partial = _raw_cost({"status": "partial", "violations": []})
    failed = _raw_cost({"status": "failed", "violations": []})
    assert partial == 2.0
    assert failed == 10.0


def test_file_checksum_is_stable(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    assert file_sha256(source) == file_sha256(source)
    assert file_sha256(tmp_path / "missing.csv") is None
