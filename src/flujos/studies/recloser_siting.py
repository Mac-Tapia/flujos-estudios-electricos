"""Ubicación óptima de reconectadores con confiabilidad y protección como gates."""

from __future__ import annotations

import itertools
from typing import Any, Iterable, Mapping

from flujos.planning.candidates import unique_installable


def generate_recloser_candidates(
    rows: Iterable[Mapping[str, Any]], *, allowed_voltage_kv: Iterable[float]
) -> dict[str, Any]:
    allowed = set(float(value) for value in allowed_voltage_kv)
    prepared = []
    for row in rows:
        item = dict(row)
        item["installation_allowed"] = (
            bool(item.get("installation_allowed", True))
            and item.get("nominal_kv") in allowed
            and item.get("protection_compatible") is True
            and float(item.get("interrupting_capacity_ka") or 0) > 0
        )
        prepared.append(item)
    accepted, rejected = unique_installable(
        prepared,
        required=(
            "element",
            "bus",
            "nominal_kv",
            "interrupting_capacity_ka",
            "latitude",
            "longitude",
            "failure_rate_per_year",
        ),
    )
    return {
        "status": "complete" if accepted else "incomplete",
        "candidates": accepted,
        "rejected": rejected,
    }


def reliability_sequence(case: Mapping[str, Any]) -> dict[str, float]:
    """falla → disparo → aislamiento → reconexión → transferencia → reparación."""
    required = (
        "customers_total",
        "customers_interrupted",
        "customers_restorable",
        "failure_rate_per_year",
        "isolation_time_h",
        "reclosing_time_h",
        "transfer_time_h",
        "repair_time_h",
        "load_mw",
    )
    missing = [key for key in required if case.get(key) is None]
    if missing:
        raise ValueError(f"Datos de confiabilidad incompletos: {missing}")
    total = float(case["customers_total"])
    interrupted = float(case["customers_interrupted"])
    restored = min(interrupted, float(case["customers_restorable"]))
    rate = float(case["failure_rate_per_year"])
    isolation = float(case["isolation_time_h"])
    restoration = float(case["reclosing_time_h"]) + float(case["transfer_time_h"])
    repair = float(case["repair_time_h"])
    customer_interruptions = rate * interrupted
    customer_hours = rate * (
        restored * (isolation + restoration) + (interrupted - restored) * repair
    )
    saifi = customer_interruptions / total if total else 0.0
    saidi = customer_hours / total if total else 0.0
    ens = (
        rate
        * float(case["load_mw"])
        * ((isolation + restoration) + repair * (1 - restored / interrupted if interrupted else 0))
    )
    return {
        "customers_interrupted": interrupted,
        "customers_restorable": restored,
        "isolation_time_h": isolation,
        "transfer_time_h": float(case["transfer_time_h"]),
        "repair_time_h": repair,
        "saifi": saifi,
        "saidi_h": saidi,
        "caidi_h": saidi / saifi if saifi else 0.0,
        "asai": max(0.0, 1 - saidi / 8760),
        "ens_mwh": ens,
        "maifi": float(case["maifi"]) if case.get("maifi") is not None else 0.0,
    }


def verify_recloser_coordination(
    candidate: Mapping[str, Any], *, minimum_margin_s: float
) -> dict[str, Any]:
    required = (
        "maximum_load_current_a",
        "rated_current_a",
        "interrupting_capacity_ka",
        "maximum_fault_current_ka",
        "minimum_fault_current_a",
        "pickup_a",
        "upstream_trip_s",
        "recloser_trip_s",
        "downstream_trip_s",
        "fast_slow_sequence_valid",
    )
    missing = [key for key in required if candidate.get(key) is None]
    if missing:
        return {"valid": False, "missing": missing, "failed": []}
    failed: list[str] = []
    checks = {
        "load_capacity": candidate["rated_current_a"] >= candidate["maximum_load_current_a"],
        "interrupting_capacity": candidate["interrupting_capacity_ka"]
        >= candidate["maximum_fault_current_ka"],
        "fault_sensitivity": candidate["pickup_a"] <= candidate["minimum_fault_current_a"],
        "upstream_margin": candidate["upstream_trip_s"] - candidate["recloser_trip_s"]
        >= minimum_margin_s,
        "downstream_margin": candidate["recloser_trip_s"] - candidate["downstream_trip_s"]
        >= minimum_margin_s,
        "fast_slow_sequence": candidate["fast_slow_sequence_valid"] is True,
    }
    failed.extend(key for key, value in checks.items() if not value)
    return {"valid": not failed, "missing": [], "failed": failed, "checks": checks}


def optimize_reclosers(
    candidates: Iterable[Mapping[str, Any]], *, max_devices: int, budget: float | None = None
) -> dict[str, Any]:
    rows = [dict(row) for row in candidates]
    feasible = [
        row
        for row in rows
        if row.get("coordination_valid") is True
        and row.get("radial_restoration_valid") is True
        and row.get("technical_data_complete") is True
    ]
    solutions: list[dict[str, Any]] = []
    for size in range(1, min(max_devices, len(feasible)) + 1):
        for combination in itertools.combinations(feasible, size):
            capex = sum(float(row["capex"]) for row in combination)
            if budget is not None and capex > budget:
                continue
            objectives: dict[str, float] = {
                key: sum(float(row[key]) for row in combination)
                for key in ("saidi_after_h", "saifi_after", "ens_after_mwh", "annualized_cost")
            }
            solutions.append(
                {
                    "devices": [row["element"] for row in combination],
                    "locations": [
                        {
                            key: row.get(key)
                            for key in (
                                "element",
                                "bus",
                                "from_bus",
                                "to_bus",
                                "latitude",
                                "longitude",
                            )
                        }
                        for row in combination
                    ],
                    "objectives": objectives,
                    "capex": capex,
                    "equipment": [row.get("equipment") for row in combination],
                    "protection_settings": [row.get("protection_settings") for row in combination],
                    "coordination_evidence": [
                        row.get("coordination_evidence") for row in combination
                    ],
                    "active_constraints": [
                        "coordination",
                        "interrupting_capacity",
                        "radial_restoration",
                        "budget",
                    ],
                }
            )

    def dominates(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
        left_values: Mapping[str, float] = left["objectives"]
        right_values: Mapping[str, float] = right["objectives"]
        return all(left_values[key] <= right_values[key] for key in right_values) and any(
            left_values[key] < right_values[key] for key in right_values
        )

    nondominated = [
        item for item in solutions if not any(dominates(other, item) for other in solutions)
    ]
    nondominated.sort(
        key=lambda item: (sum(dict(item["objectives"]).values()), len(item["devices"]))
    )
    return {
        "status": "complete" if nondominated else "incomplete",
        "optimization_complete": bool(nondominated),
        "pareto_front": nondominated,
        "selected": nondominated[0] if nondominated else None,
        "selection_method": "Pareto + deterministic compromise; external TOPSIS/VIKOR weights may replace compromise",
        "category_pide": "mejoramiento",
        "rejected": [row for row in rows if row not in feasible],
    }
