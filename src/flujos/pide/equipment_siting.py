"""Ubicación de reconectadores y reguladores con gates técnicos explícitos."""

from __future__ import annotations

import itertools
import math
from typing import Any, Iterable, Mapping


def optimize_recloser_siting(
    candidates: Iterable[Mapping[str, Any]], *, max_devices: int, budget: float | None
) -> dict[str, Any]:
    """Enumera carteras pequeñas y minimiza costo de interrupción + anualidad.

    Cada candidato debe contener índices base/alternativa obtenidos de un estudio
    de confiabilidad y un resultado independiente de coordinación.
    """
    rows = list(candidates)
    valid: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    required = (
        "element",
        "saifi_base",
        "saifi_after",
        "saidi_base_h",
        "saidi_after_h",
        "ens_base_mwh",
        "ens_after_mwh",
        "annualized_cost",
        "interruption_cost_after",
        "coordination_valid",
        "interrupting_capacity_valid",
    )
    for row in rows:
        missing = [key for key in required if row.get(key) is None]
        if (
            missing
            or row.get("coordination_valid") is not True
            or row.get("interrupting_capacity_valid") is not True
        ):
            rejected.append(
                {
                    **dict(row),
                    "rejection": "incomplete_or_protection_infeasible",
                    "missing": missing,
                }
            )
        else:
            valid.append(dict(row))
    solutions: list[dict[str, Any]] = []
    for count in range(1, min(max_devices, len(valid)) + 1):
        for combo in itertools.combinations(valid, count):
            cost = sum(float(item["annualized_cost"]) for item in combo)
            if budget is not None and cost > budget:
                continue
            objective = cost + sum(float(item["interruption_cost_after"]) for item in combo)
            solutions.append(
                {
                    "devices": [item["element"] for item in combo],
                    "device_count": count,
                    "annualized_cost": cost,
                    "objective": objective,
                    "saifi_reduction": sum(
                        float(item["saifi_base"]) - float(item["saifi_after"]) for item in combo
                    ),
                    "saidi_reduction_h": sum(
                        float(item["saidi_base_h"]) - float(item["saidi_after_h"]) for item in combo
                    ),
                    "ens_reduction_mwh": sum(
                        float(item["ens_base_mwh"]) - float(item["ens_after_mwh"]) for item in combo
                    ),
                }
            )
    solutions.sort(
        key=lambda item: (item["objective"], -item["saidi_reduction_h"], item["device_count"])
    )
    return {
        "status": "complete" if solutions and not rejected else "incomplete",
        "selected": solutions[0] if solutions else None,
        "ranked_solutions": solutions,
        "rejected_candidates": rejected,
        "method": "exhaustive portfolio search; reliability and protection supplied by validated studies",
    }


def optimize_voltage_regulator_siting(
    candidates: Iterable[Mapping[str, Any]], *, max_devices: int, budget: float | None
) -> dict[str, Any]:
    """Selecciona reguladores solo si todos los escenarios y controles son válidos."""
    rows = list(candidates)
    ranked: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    required = (
        "element",
        "rated_current_a",
        "tap_range_pct",
        "tap_step_pct",
        "setpoint_pu",
        "deadband_pu",
        "annualized_cost",
        "voltage_deviation_after",
        "losses_after_mwh",
        "tap_operations_year",
        "all_scenarios_converged",
        "voltage_compliant",
        "thermal_compliant",
        "reverse_flow_checked",
        "volt_var_coordination_valid",
    )
    for row in rows:
        missing = [key for key in required if row.get(key) is None]
        checks = (
            "all_scenarios_converged",
            "voltage_compliant",
            "thermal_compliant",
            "reverse_flow_checked",
            "volt_var_coordination_valid",
        )
        failed = [key for key in checks if row.get(key) is not True]
        cost = row.get("annualized_cost")
        if (
            missing
            or failed
            or not isinstance(cost, (int, float))
            or not math.isfinite(cost)
            or (budget is not None and cost > budget)
        ):
            rejected.append(
                {
                    **dict(row),
                    "rejection": "incomplete_or_technical_infeasible",
                    "missing": missing,
                    "failed_checks": failed,
                }
            )
            continue
        score = (
            float(row["voltage_deviation_after"])
            + float(row["losses_after_mwh"])
            + 0.001 * float(row["tap_operations_year"])
            + float(cost)
        )
        ranked.append({**dict(row), "objective": score})
    ranked.sort(key=lambda item: item["objective"])
    selected = ranked[:max_devices]
    return {
        "status": "complete" if selected and not rejected else "incomplete",
        "selected": selected,
        "ranked_candidates": ranked,
        "rejected_candidates": rejected,
        "method": "constrained ranking after time-series, reverse-flow and Volt/VAR gates",
    }
