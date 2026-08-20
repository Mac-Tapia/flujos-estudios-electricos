"""Cierre técnico, offline y no aprobatorio para reevaluaciones PowerFactory.

El módulo compara dos exportaciones JSON ya calculadas. No abre PowerFactory,
no materializa obras y no modifica el modelo. Su salida solo determina si la
alternativa está en condiciones de pasar a revisión técnica humana.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Iterable, Literal, Mapping, Sequence

from flujos.contracts import FINAL_STATUSES, StudyStatus

ReevaluationStatus = Literal[
    "incomplete",
    "regression",
    "no_improvement",
    "eligible_for_technical_review",
]
Direction = Literal["lower", "higher", "observed_only"]


@dataclass(frozen=True)
class Indicator:
    """Indicador técnico extraído de un bloque de estudio."""

    name: str
    value: float
    direction: Direction
    unit: str | None
    source: str


# Conserva números que forman parte de identificadores (LINE-1, BUS_02, B3)
# y elimina solo magnitudes, para que un cambio de valor no parezca una nueva
# categoría de violación sin ocultar el cambio de elemento afectado.
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_-])[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z0-9_-])"
)


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _nested_number(payload: Mapping[str, Any], path: str) -> float | None:
    value: Any = payload
    for part in path.split("."):
        if not isinstance(value, Mapping):
            return None
        value = value.get(part)
    return _as_float(value)


def _first_number(payload: Mapping[str, Any], paths: Sequence[str]) -> tuple[float, str] | None:
    for path in paths:
        value = _nested_number(payload, path)
        if value is not None:
            return value, path
    return None


def _record_numbers(records: Sequence[Any], *keys: str) -> list[float]:
    values: list[float] = []
    for record in records:
        if not isinstance(record, Mapping):
            continue
        for key in keys:
            value = _as_float(record.get(key))
            if value is not None:
                values.append(value)
                break
    return values


def _put(
    indicators: dict[str, Indicator],
    name: str,
    value: float | None,
    direction: Direction,
    unit: str | None,
    source: str,
) -> None:
    if value is not None:
        indicators[name] = Indicator(name, value, direction, unit, source)


def extract_technical_indicators(study: str, payload: Mapping[str, Any]) -> dict[str, Indicator]:
    """Extrae solo magnitudes cuya dirección técnica está definida con claridad.

    Las magnitudes ambiguas (por ejemplo, corriente máxima de cortocircuito sin
    capacidad interruptiva) se reportan como ``observed_only`` y nunca producen
    por sí solas una mejora o regresión.
    """

    indicators: dict[str, Indicator] = {}
    records_raw = payload.get("records")
    records: Sequence[Any] = records_raw if isinstance(records_raw, list) else []
    violations = payload.get("violations")
    if isinstance(violations, list):
        _put(
            indicators,
            "violation_count",
            float(len(violations)),
            "lower",
            "count",
            "violations",
        )
    _put(
        indicators,
        "record_count",
        float(len(records)),
        "observed_only",
        "count",
        "records",
    )

    coverage = _first_number(payload, ("coverage.ratio", "summary.coverage.ratio"))
    if coverage:
        _put(indicators, "coverage_ratio", coverage[0], "observed_only", "pu", coverage[1])

    if study == "load_flow":
        loadings = _record_numbers(records, "loading_pct")
        voltages = _record_numbers(records, "u_pu")
        _put(
            indicators,
            "max_loading_pct",
            max(loadings) if loadings else None,
            "lower",
            "%",
            "records.loading_pct",
        )
        _put(
            indicators,
            "max_voltage_deviation_pu",
            max((abs(value - 1.0) for value in voltages), default=None),
            "lower",
            "pu",
            "records.u_pu",
        )
        _put(
            indicators,
            "min_voltage_pu",
            min(voltages) if voltages else None,
            "observed_only",
            "pu",
            "records.u_pu",
        )
        _put(
            indicators,
            "max_voltage_pu",
            max(voltages) if voltages else None,
            "observed_only",
            "pu",
            "records.u_pu",
        )
    elif study == "short_circuit":
        currents = _record_numbers(records, "ikss_ka", "fault_duty_ka")
        margins: list[float] = []
        for record in records:
            if not isinstance(record, Mapping):
                continue
            capacity = _as_float(record.get("interrupting_capacity_ka"))
            duty = _as_float(record.get("fault_duty_ka"))
            if duty is None:
                duty = _as_float(record.get("ikss_ka"))
            if capacity is not None and duty is not None:
                margins.append(capacity - duty)
        _put(
            indicators,
            "max_fault_current_ka",
            max(currents) if currents else None,
            "observed_only",
            "kA",
            "records.ikss_ka|fault_duty_ka",
        )
        _put(
            indicators,
            "minimum_interrupting_margin_ka",
            min(margins) if margins else None,
            "higher",
            "kA",
            "records.interrupting_capacity_ka-duty_ka",
        )
    elif study == "reliability":
        reliability_specs: tuple[tuple[str, tuple[str, ...], Direction, str], ...] = (
            ("ens_mwh", ("summary.state_ens_mwh",), "lower", "MWh"),
            ("saidi_h", ("summary.state_saidi_h",), "lower", "h"),
            ("saifi", ("summary.state_saifi",), "lower", "interruptions/customer"),
            (
                "critical_compositions",
                ("summary.n_critical_compositions",),
                "lower",
                "count",
            ),
        )
        for name, paths, direction, unit in reliability_specs:
            found = _first_number(payload, paths)
            if found:
                _put(indicators, name, found[0], direction, unit, found[1])
    elif study == "stability":
        stability_specs: tuple[tuple[str, tuple[str, ...], Direction, str], ...] = (
            ("collapse_margin_mw", ("summary.collapse_margin_mw",), "higher", "MW"),
            ("collapse_margin_pu", ("summary.collapse_margin_pu",), "higher", "pu"),
            ("permissible_load_mw", ("summary.permissible_load_mw",), "higher", "MW"),
        )
        for name, paths, direction, unit in stability_specs:
            found = _first_number(payload, paths)
            if found:
                _put(indicators, name, found[0], direction, unit, found[1])
        frequencies = _record_numbers(records, "f_hz")
        _put(
            indicators,
            "max_frequency_deviation_hz",
            max((abs(value - 60.0) for value in frequencies), default=None),
            "lower",
            "Hz",
            "records.f_hz",
        )
    elif study == "protection_coordination":
        found = _first_number(
            payload,
            ("coverage.coordination_pairs_validated", "summary.coverage.coordination_pairs_validated"),
        )
        if found:
            _put(
                indicators,
                "coordination_pairs_validated",
                found[0],
                "observed_only",
                "count",
                found[1],
            )
        margins = _record_numbers(records, "coordination_margin_s", "margin_s")
        _put(
            indicators,
            "minimum_coordination_margin_s",
            min(margins) if margins else None,
            "higher",
            "s",
            "records.coordination_margin_s|margin_s",
        )
    elif study == "network_planning_optimization":
        found = _first_number(payload, ("summary.n_candidates",))
        if found:
            _put(indicators, "reinforcement_candidates", found[0], "lower", "count", found[1])
        loadings = _record_numbers(records, "loading_pct")
        _put(
            indicators,
            "max_loading_pct",
            max(loadings) if loadings else None,
            "lower",
            "%",
            "records.loading_pct",
        )
    elif study == "substation_siting":
        found = _first_number(payload, ("summary.imbalance_pct",))
        if found:
            _put(indicators, "demand_imbalance_pct", found[0], "lower", "%", found[1])
    elif study == "load_transfer":
        found = _first_number(payload, ("summary.max_feasible_transfer_mw",))
        if found:
            _put(
                indicators,
                "max_feasible_transfer_mw",
                found[0],
                "higher",
                "MW",
                found[1],
            )
    elif study == "demand":
        found = _first_number(payload, ("summary.p_total_mw",))
        if found:
            _put(indicators, "total_demand_mw", found[0], "observed_only", "MW", found[1])

    return indicators


def _canonical_fingerprint(payload: Mapping[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(raw.encode("utf-8")).hexdigest()


def assess_powerfactory_traceability(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Comprueba evidencia mínima de que una exportación proviene de PowerFactory."""

    missing: list[str] = []
    project = str(payload.get("project") or "").strip()
    if not project:
        missing.append("project")
    scenarios = payload.get("scenarios")
    if not isinstance(scenarios, Mapping) or not scenarios:
        missing.append("scenarios")

    metadata = payload.get("metadata")
    if not isinstance(metadata, Mapping):
        missing.append("metadata")
        metadata = {}
    timestamp = metadata.get("generated_at_utc") or metadata.get("timestamp_utc")
    if not str(timestamp or "").strip():
        missing.append("metadata.generated_at_utc|timestamp_utc")
    pf_identity = (
        metadata.get("powerfactory_installation")
        or metadata.get("powerfactory_path")
        or metadata.get("powerfactory_version")
    )
    if not str(pf_identity or "").strip():
        missing.append(
            "metadata.powerfactory_installation|powerfactory_path|powerfactory_version"
        )
    for key in ("settings_sha256", "norms_sha256"):
        if not str(metadata.get(key) or "").strip():
            missing.append(f"metadata.{key}")

    provenance = payload.get("provenance")
    if isinstance(provenance, Mapping):
        if provenance.get("fitness_kind") == "offline_proxy":
            missing.append("provenance.offline_proxy_not_powerfactory")
        if provenance.get("powerfactory_reevaluated") is False:
            missing.append("provenance.powerfactory_reevaluated=false")

    return {
        "sufficient": not missing,
        "project": project,
        "timestamp_utc": timestamp,
        "powerfactory_identity": pf_identity,
        "settings_sha256": metadata.get("settings_sha256"),
        "norms_sha256": metadata.get("norms_sha256"),
        "missing_or_invalid": missing,
        "dataset_fingerprint_sha256": _canonical_fingerprint(payload),
    }


def _study_issues(
    dataset: str,
    scenario: str,
    study: str,
    payload: Any,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []

    def add(code: str, detail: str) -> None:
        issues.append(
            {
                "dataset": dataset,
                "scenario": scenario,
                "study": study,
                "code": code,
                "detail": detail,
            }
        )

    if not isinstance(payload, Mapping):
        add("missing_study", "No existe un bloque de estudio estructurado.")
        return issues

    raw_status = payload.get("status")
    if raw_status not in FINAL_STATUSES:
        add("invalid_or_missing_status", f"status={raw_status!r}")
    elif raw_status != StudyStatus.SUCCESS.value:
        add("non_success_status", f"status={raw_status!r}")
    if payload.get("ok") is not True:
        add("study_not_ok", f"ok={payload.get('ok')!r}")
    if not isinstance(payload.get("violations"), list):
        add("invalid_or_missing_violations", "violations debe ser una lista explícita.")
    if not isinstance(payload.get("records"), list):
        add("invalid_or_missing_records", "records debe ser una lista explícita.")
    quality = payload.get("data_quality")
    if not isinstance(quality, Mapping):
        add("missing_data_quality", "Falta data_quality estructurado.")
    elif quality.get("complete") is not True:
        add("incomplete_data_quality", f"complete={quality.get('complete')!r}")
    declared_study = payload.get("study")
    if declared_study is not None and declared_study != study:
        add("study_identity_mismatch", f"study declarado={declared_study!r}")
    declared_scenario = payload.get("scenario")
    if declared_scenario is not None and not str(declared_scenario).strip():
        add("empty_scenario_identity", "scenario declarado está vacío.")
    return issues


def _violation_signature(value: Any) -> str:
    if isinstance(value, str):
        compact = " ".join(value.casefold().split())
        return _NUMBER_RE.sub("<n>", compact)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _violation_differences(
    baseline: Sequence[Any], alternative: Sequence[Any]
) -> tuple[list[str], list[str]]:
    baseline_counts = Counter(_violation_signature(value) for value in baseline)
    alternative_counts = Counter(_violation_signature(value) for value in alternative)
    introduced = sorted((alternative_counts - baseline_counts).elements())
    resolved = sorted((baseline_counts - alternative_counts).elements())
    return introduced, resolved


def _compare_value(
    baseline: Indicator,
    alternative: Indicator,
    *,
    absolute_tolerance: float,
    relative_tolerance: float,
) -> dict[str, Any]:
    delta = alternative.value - baseline.value
    allowed = max(absolute_tolerance, abs(baseline.value) * relative_tolerance)
    if baseline.direction == "observed_only":
        classification = "observed_only"
    elif abs(delta) <= allowed:
        classification = "unchanged"
    elif baseline.direction == "lower":
        classification = "improvement" if delta < 0 else "regression"
    else:
        classification = "improvement" if delta > 0 else "regression"
    return {
        "indicator": baseline.name,
        "direction": baseline.direction,
        "unit": baseline.unit or alternative.unit,
        "baseline": baseline.value,
        "alternative": alternative.value,
        "delta": delta,
        "relative_delta": delta / abs(baseline.value) if baseline.value != 0 else None,
        "allowed_delta": allowed,
        "classification": classification,
        "baseline_source": baseline.source,
        "alternative_source": alternative.source,
    }


def reevaluate_results(
    baseline: Mapping[str, Any],
    alternative: Mapping[str, Any],
    *,
    required_studies: Iterable[str],
    required_scenarios: Iterable[str] | None = None,
    absolute_tolerance: float = 1e-6,
    relative_tolerance: float = 1e-4,
) -> dict[str, Any]:
    """Compara una base y una alternativa sin inferir aprobación de inversión.

    ``eligible_for_technical_review`` significa únicamente que, para el alcance
    solicitado, existe al menos una mejora y no se detectaron regresiones. La
    aprobación final siempre permanece fuera de este módulo.
    """

    studies = tuple(dict.fromkeys(str(value).strip() for value in required_studies if str(value).strip()))
    if not studies:
        raise ValueError("required_studies debe contener al menos un estudio")
    if absolute_tolerance < 0 or relative_tolerance < 0:
        raise ValueError("Las tolerancias no pueden ser negativas")

    baseline_scenarios_raw = baseline.get("scenarios")
    alternative_scenarios_raw = alternative.get("scenarios")
    baseline_scenarios: Mapping[str, Any] = (
        baseline_scenarios_raw if isinstance(baseline_scenarios_raw, Mapping) else {}
    )
    alternative_scenarios: Mapping[str, Any] = (
        alternative_scenarios_raw if isinstance(alternative_scenarios_raw, Mapping) else {}
    )
    if required_scenarios is None:
        scenarios = tuple(sorted(set(baseline_scenarios) | set(alternative_scenarios)))
    else:
        scenarios = tuple(
            dict.fromkeys(str(value).strip() for value in required_scenarios if str(value).strip())
        )

    baseline_trace = assess_powerfactory_traceability(baseline)
    alternative_trace = assess_powerfactory_traceability(alternative)
    same_project = bool(
        baseline_trace["project"]
        and baseline_trace["project"] == alternative_trace["project"]
    )
    distinct_datasets = (
        baseline_trace["dataset_fingerprint_sha256"]
        != alternative_trace["dataset_fingerprint_sha256"]
    )
    same_norms = bool(
        baseline_trace["norms_sha256"]
        and baseline_trace["norms_sha256"] == alternative_trace["norms_sha256"]
    )

    issues: list[dict[str, Any]] = []
    if not scenarios:
        issues.append(
            {
                "dataset": "both",
                "scenario": None,
                "study": None,
                "code": "missing_scenarios",
                "detail": "No hay escenarios para comparar.",
            }
        )
    for label, trace in (("baseline", baseline_trace), ("alternative", alternative_trace)):
        for missing in trace["missing_or_invalid"]:
            issues.append(
                {
                    "dataset": label,
                    "scenario": None,
                    "study": None,
                    "code": "insufficient_powerfactory_traceability",
                    "detail": missing,
                }
            )
    if not same_project:
        issues.append(
            {
                "dataset": "both",
                "scenario": None,
                "study": None,
                "code": "project_mismatch",
                "detail": (
                    f"baseline={baseline_trace['project']!r}, "
                    f"alternative={alternative_trace['project']!r}"
                ),
            }
        )
    if not same_norms:
        issues.append(
            {
                "dataset": "both",
                "scenario": None,
                "study": None,
                "code": "norms_mismatch",
                "detail": "Los checksums normativos no coinciden.",
            }
        )
    if not distinct_datasets:
        issues.append(
            {
                "dataset": "both",
                "scenario": None,
                "study": None,
                "code": "datasets_not_distinct",
                "detail": "La base y la alternativa tienen el mismo contenido canónico.",
            }
        )

    comparisons: dict[str, dict[str, Any]] = {}
    improvements: list[dict[str, Any]] = []
    regressions: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []

    for scenario in scenarios:
        baseline_studies = baseline_scenarios.get(scenario)
        alternative_studies = alternative_scenarios.get(scenario)
        baseline_studies = baseline_studies if isinstance(baseline_studies, Mapping) else {}
        alternative_studies = alternative_studies if isinstance(alternative_studies, Mapping) else {}
        scenario_comparison: dict[str, Any] = {}

        for study in studies:
            baseline_block = baseline_studies.get(study)
            alternative_block = alternative_studies.get(study)
            issues.extend(_study_issues("baseline", scenario, study, baseline_block))
            issues.extend(_study_issues("alternative", scenario, study, alternative_block))

            baseline_payload = baseline_block if isinstance(baseline_block, Mapping) else {}
            alternative_payload = alternative_block if isinstance(alternative_block, Mapping) else {}
            baseline_indicators = extract_technical_indicators(study, baseline_payload)
            alternative_indicators = extract_technical_indicators(study, alternative_payload)
            indicator_rows: list[dict[str, Any]] = []

            for name in sorted(set(baseline_indicators) | set(alternative_indicators)):
                baseline_indicator = baseline_indicators.get(name)
                alternative_indicator = alternative_indicators.get(name)
                if baseline_indicator is None:
                    row = {
                        "indicator": name,
                        "classification": "new_observation_in_alternative",
                        "baseline": None,
                        "alternative": alternative_indicator.value if alternative_indicator else None,
                        "direction": alternative_indicator.direction if alternative_indicator else None,
                        "unit": alternative_indicator.unit if alternative_indicator else None,
                    }
                    observations.append({"scenario": scenario, "study": study, **row})
                elif alternative_indicator is None:
                    row = {
                        "indicator": name,
                        "classification": "missing_in_alternative",
                        "baseline": baseline_indicator.value,
                        "alternative": None,
                        "direction": baseline_indicator.direction,
                        "unit": baseline_indicator.unit,
                    }
                    issues.append(
                        {
                            "dataset": "alternative",
                            "scenario": scenario,
                            "study": study,
                            "code": "technical_indicator_missing_in_alternative",
                            "detail": name,
                        }
                    )
                else:
                    row = _compare_value(
                        baseline_indicator,
                        alternative_indicator,
                        absolute_tolerance=absolute_tolerance,
                        relative_tolerance=relative_tolerance,
                    )
                    event = {"scenario": scenario, "study": study, **row}
                    if row["classification"] == "improvement":
                        improvements.append(event)
                    elif row["classification"] == "regression":
                        regressions.append(event)
                    else:
                        observations.append(event)
                indicator_rows.append(row)

            baseline_violations_raw = baseline_payload.get("violations")
            alternative_violations_raw = alternative_payload.get("violations")
            baseline_violations: list[Any] = (
                baseline_violations_raw if isinstance(baseline_violations_raw, list) else []
            )
            alternative_violations: list[Any] = (
                alternative_violations_raw
                if isinstance(alternative_violations_raw, list)
                else []
            )
            introduced, resolved = _violation_differences(
                baseline_violations, alternative_violations
            )
            for signature in introduced:
                regressions.append(
                    {
                        "scenario": scenario,
                        "study": study,
                        "indicator": "introduced_violation_signature",
                        "classification": "regression",
                        "signature": signature,
                    }
                )
            for signature in resolved:
                improvements.append(
                    {
                        "scenario": scenario,
                        "study": study,
                        "indicator": "resolved_violation_signature",
                        "classification": "improvement",
                        "signature": signature,
                    }
                )

            scenario_comparison[study] = {
                "baseline_status": baseline_payload.get("status"),
                "alternative_status": alternative_payload.get("status"),
                "baseline_violation_count": len(baseline_violations),
                "alternative_violation_count": len(alternative_violations),
                "violation_delta": len(alternative_violations) - len(baseline_violations),
                "introduced_violation_signatures": introduced,
                "resolved_violation_signatures": resolved,
                "indicators": indicator_rows,
            }
        comparisons[scenario] = scenario_comparison

    complete = not issues
    powerfactory_reevaluated = bool(
        complete
        and baseline_trace["sufficient"]
        and alternative_trace["sufficient"]
        and same_project
        and same_norms
        and distinct_datasets
    )
    if not complete or not powerfactory_reevaluated:
        status: ReevaluationStatus = "incomplete"
    elif regressions:
        status = "regression"
    elif not improvements:
        status = "no_improvement"
    else:
        status = "eligible_for_technical_review"

    messages = {
        "incomplete": "La evidencia es incompleta o no trazable; no procede el cierre técnico.",
        "regression": "Se detectaron regresiones técnicas; la alternativa requiere corrección.",
        "no_improvement": "No se detectaron regresiones ni mejoras técnicas demostrables.",
        "eligible_for_technical_review": (
            "No se detectaron regresiones y existe al menos una mejora; procede revisión "
            "técnica humana, no aprobación automática."
        ),
    }
    return {
        "schema_version": 1,
        "status": status,
        "message": messages[status],
        "project": baseline_trace["project"] if same_project else None,
        "required_scenarios": list(scenarios),
        "required_studies": list(studies),
        "powerfactory_reevaluated": powerfactory_reevaluated,
        "automatic_final_approval": False,
        "requires_human_technical_review": True,
        "completeness": {
            "complete": complete,
            "issue_count": len(issues),
            "issues": issues,
        },
        "traceability": {
            "baseline": baseline_trace,
            "alternative": alternative_trace,
            "same_project": same_project,
            "same_norms": same_norms,
            "distinct_datasets": distinct_datasets,
        },
        "summary": {
            "improvement_count": len(improvements),
            "regression_count": len(regressions),
            "observation_count": len(observations),
        },
        "improvements": improvements,
        "regressions": regressions,
        "observations": observations,
        "scenario_comparisons": comparisons,
    }
