"""Ejecución trazable de escenarios PIDE en PowerFactory."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from flujos.contracts import file_sha256, runtime_metadata

PIDE_STUDIES = (
    "load_flow",
    "short_circuit",
    "reliability",
    "protection_coordination",
    "network_planning_optimization",
    "demand",
    "load_transfer",
)


def select_powerfactory_scenarios(
    bridge: Any, rows: Iterable[Mapping[str, Any]]
) -> tuple[list[Any], list[dict[str, Any]]]:
    available = bridge.list_scenarios()
    selected: list[Any] = []
    errors: list[dict[str, Any]] = []
    by_key = {str(item.key): item for item in available}
    by_name: dict[str, list[Any]] = {}
    for item in available:
        by_name.setdefault(str(item.name), []).append(item)
    for row in rows:
        requested = str(row.get("pf_study_case") or "")
        match = by_key.get(requested)
        if match is None:
            candidates = by_name.get(requested, [])
            if len(candidates) == 1:
                match = candidates[0]
            elif len(candidates) > 1:
                errors.append(
                    {
                        "scenario": requested,
                        "error": "ambiguous_study_case_name",
                        "keys": [item.key for item in candidates],
                    }
                )
                continue
        if match is None:
            errors.append({"scenario": requested, "error": "study_case_not_found"})
            continue
        if match not in selected:
            selected.append(match)
    return selected, errors


def execute_pide_powerfactory(
    bridge: Any,
    *,
    scenario_rows: Iterable[Mapping[str, Any]],
    input_checksums: Mapping[str, str | None],
    output_path: str | Path,
    study_types: tuple[str, ...] = PIDE_STUDIES,
) -> dict[str, Any]:
    """Ejecuta únicamente Study Cases declarados; falla si alguno no existe."""
    rows = list(scenario_rows)
    selected, errors = select_powerfactory_scenarios(bridge, rows)
    required_names = {str(row.get("pf_study_case") or "") for row in rows}
    if errors or len(selected) != len(required_names):
        return {"status": "invalid", "complete": False, "errors": errors, "results": None}
    if not selected:
        return {
            "status": "invalid",
            "complete": False,
            "errors": [{"error": "no_scenarios"}],
            "results": None,
        }
    results = bridge.run_all_studies_all_scenarios(study_types=study_types, scenarios=selected)
    missing: list[str] = []
    failed: list[str] = []
    for scenario in selected:
        studies = (results.get("scenarios") or {}).get(scenario.key) or {}
        for study in study_types:
            payload = studies.get(study)
            if not isinstance(payload, Mapping):
                missing.append(f"{scenario.key}:{study}")
            elif payload.get("status") != "success":
                failed.append(f"{scenario.key}:{study}:{payload.get('status')}")
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    envelope = {
        "status": "complete" if not missing and not failed else "incomplete",
        "complete": not missing and not failed,
        "metadata": {
            **runtime_metadata(),
            "input_checksums": dict(input_checksums),
            "study_types": list(study_types),
            "declared_scenarios": rows,
        },
        "missing_studies": missing,
        "failed_or_partial_studies": failed,
        "results": results,
    }
    target.write_text(
        json.dumps(envelope, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    envelope["result_file"] = str(target)
    envelope["result_sha256"] = file_sha256(target)
    return envelope
