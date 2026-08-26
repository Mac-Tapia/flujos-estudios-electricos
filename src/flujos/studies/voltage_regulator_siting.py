"""Ubicación y dimensionamiento de reguladores con simulación temporal."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from flujos.planning.candidates import unique_installable


def generate_regulator_candidates(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    prepared = []
    for row in rows:
        item = dict(row)
        reason = any(
            (
                item.get("undervoltage"),
                item.get("overvoltage"),
                item.get("long_feeder"),
                item.get("high_voltage_drop"),
                item.get("section_change"),
                item.get("high_demand_branch"),
                item.get("distributed_generation"),
                item.get("existing_regulator_or_oltc"),
            )
        )
        item["installation_allowed"] = bool(item.get("installation_allowed", True)) and reason
        prepared.append(item)
    required = (
        "element",
        "bus",
        "nominal_kv",
        "rated_current_a",
        "through_power_kva",
        "latitude",
        "longitude",
    )
    accepted, rejected = unique_installable(prepared, required=required)
    return {
        "status": "complete" if accepted else "incomplete",
        "candidates": accepted,
        "rejected": rejected,
    }


def validate_regulator_model(candidate: Mapping[str, Any]) -> dict[str, Any]:
    required = (
        "connection",
        "nominal_kv",
        "rated_current_a",
        "through_power_kva",
        "tap_range_pct",
        "tap_count",
        "tap_step_pct",
        "setpoint_pu",
        "deadband_pu",
        "delay_s",
        "line_drop_compensation",
        "max_tap_operations_year",
        "control_strategy",
        "reverse_flow_mode",
    )
    missing = [key for key in required if candidate.get(key) is None]
    invalid = []
    if candidate.get("connection") not in {"single_phase", "three_phase"}:
        invalid.append("connection")
    for key in (
        "nominal_kv",
        "rated_current_a",
        "through_power_kva",
        "tap_range_pct",
        "tap_count",
        "tap_step_pct",
    ):
        if candidate.get(key) is not None and float(candidate[key]) <= 0:
            invalid.append(key)
    return {"valid": not missing and not invalid, "missing": missing, "invalid": invalid}


def summarize_time_series(
    records: Iterable[Mapping[str, Any]],
    *,
    voltage_min_pu: float,
    voltage_max_pu: float,
    max_tap_operations_year: int,
) -> dict[str, Any]:
    rows = list(records)
    required = (
        "scenario",
        "hour",
        "minimum_voltage_pu",
        "maximum_voltage_pu",
        "losses_mwh",
        "tap_operations",
        "loading_pct",
        "converged",
    )
    missing = [
        (index, key) for index, row in enumerate(rows) for key in required if row.get(key) is None
    ]
    if not rows or missing:
        return {"complete": False, "missing": missing}
    violations = sum(
        int(
            row["minimum_voltage_pu"] < voltage_min_pu or row["maximum_voltage_pu"] > voltage_max_pu
        )
        for row in rows
    )
    operations = sum(int(row["tap_operations"]) for row in rows)
    return {
        "complete": all(row["converged"] is True for row in rows),
        "voltage_violations": violations,
        "voltage_deviation_squared": sum(
            (float(row["minimum_voltage_pu"]) - 1) ** 2
            + (float(row["maximum_voltage_pu"]) - 1) ** 2
            for row in rows
        ),
        "losses_mwh": sum(float(row["losses_mwh"]) for row in rows),
        "tap_operations_year": operations,
        "tap_operations_compliant": operations <= max_tap_operations_year,
        "maximum_loading_pct": max(float(row["loading_pct"]) for row in rows),
        "thermal_compliant": all(float(row["loading_pct"]) <= 100 for row in rows),
        "reverse_flow_evaluated": any(bool(row.get("reverse_flow")) for row in rows),
        "scenario_count": len({row["scenario"] for row in rows}),
    }


def optimize_voltage_regulators(
    candidates: Iterable[Mapping[str, Any]], *, max_devices: int, budget: float | None = None
) -> dict[str, Any]:
    alternatives = []
    rejected = []
    for source in candidates:
        row = dict(source)
        checks = (
            "model_valid",
            "time_series_complete",
            "voltage_compliant",
            "thermal_compliant",
            "tap_operations_compliant",
            "volt_var_coordination_valid",
            "reverse_flow_compatible",
        )
        failed = [key for key in checks if row.get(key) is not True]
        if failed or (budget is not None and float(row.get("capex") or 0) > budget):
            rejected.append({**row, "failed_checks": failed})
            continue
        objectives = {
            "voltage_deviation": float(row["voltage_deviation"]),
            "losses_mwh": float(row["losses_mwh"]),
            "tap_operations": float(row["tap_operations_year"]),
            "annualized_cost": float(row["annualized_cost"]),
            "device_count": 1.0,
        }
        alternatives.append({**row, "objectives": objectives})
    pareto = [
        item
        for item in alternatives
        if not any(
            all(other["objectives"][key] <= item["objectives"][key] for key in item["objectives"])
            and any(
                other["objectives"][key] < item["objectives"][key] for key in item["objectives"]
            )
            for other in alternatives
        )
    ]
    pareto.sort(key=lambda item: sum(item["objectives"].values()))
    best_non_regulator = min(
        (item for item in pareto if item.get("technology") != "voltage_regulator"),
        key=lambda item: sum(item["objectives"].values()),
        default=None,
    )
    selected = pareto[:max_devices]
    if (
        best_non_regulator
        and selected
        and sum(best_non_regulator["objectives"].values()) < sum(selected[0]["objectives"].values())
    ):
        selected = [best_non_regulator]
    return {
        "status": "complete" if selected else "incomplete",
        "optimization_complete": bool(selected),
        "pareto_front": pareto,
        "selected": selected,
        "rejected": rejected,
        "compared_technologies": sorted({str(item.get("technology")) for item in alternatives}),
        "selection_rule": "regulator is not selected when a feasible alternative dominates",
    }
