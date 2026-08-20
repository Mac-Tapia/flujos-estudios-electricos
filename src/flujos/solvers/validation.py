"""Comparacion conservadora de dos soluciones fisicas independientes."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Any

from flujos.solvers.base import PowerFlowResult


@dataclass(frozen=True)
class ValidationTolerance:
    voltage_pu: float = 0.005
    angle_deg: float = 0.5
    loading_percent: float = 2.0
    require_line_coverage: bool = True

    def __post_init__(self) -> None:
        if min(self.voltage_pu, self.angle_deg, self.loading_percent) < 0:
            raise ValueError("validation tolerances cannot be negative")


def compare_power_flows(
    reference: PowerFlowResult,
    candidate: PowerFlowResult,
    tolerance: ValidationTolerance | None = None,
) -> dict[str, Any]:
    tol = tolerance or ValidationTolerance()
    issues: list[dict[str, Any]] = []
    reference_buses = {item.bus_id: item for item in reference.buses}
    candidate_buses = {item.bus_id: item for item in candidate.buses}
    common_buses = sorted(reference_buses.keys() & candidate_buses.keys())
    for bus_id in common_buses:
        ref, got = reference_buses[bus_id], candidate_buses[bus_id]
        dv = abs(ref.voltage_pu - got.voltage_pu)
        da = abs(ref.angle_deg - got.angle_deg)
        if not isfinite(dv) or dv > tol.voltage_pu:
            issues.append({"element": bus_id, "metric": "voltage_pu", "difference": dv})
        if not isfinite(da) or da > tol.angle_deg:
            issues.append({"element": bus_id, "metric": "angle_deg", "difference": da})
    reference_lines = {item.line_id: item for item in reference.lines}
    candidate_lines = {item.line_id: item for item in candidate.lines}
    common_lines = sorted(reference_lines.keys() & candidate_lines.keys())
    for line_id in common_lines:
        delta = abs(
            reference_lines[line_id].loading_percent - candidate_lines[line_id].loading_percent
        )
        if not isfinite(delta) or delta > tol.loading_percent:
            issues.append({"element": line_id, "metric": "loading_percent", "difference": delta})
    line_coverage_complete = len(common_lines) == len(reference_lines) == len(candidate_lines)
    complete = (
        reference.converged
        and candidate.converged
        and len(common_buses) == len(reference_buses) == len(candidate_buses)
        and (line_coverage_complete or not tol.require_line_coverage)
    )
    return {
        "ok": complete and not issues,
        "status": "success" if complete and not issues else "failed",
        "reference_solver": reference.solver,
        "candidate_solver": candidate.solver,
        "coverage": {
            "common_buses": len(common_buses),
            "common_lines": len(common_lines),
            "line_coverage_complete": line_coverage_complete,
        },
        "tolerances": asdict(tol),
        "issues": issues,
        "approval_allowed": False,
        "note": "Cross-validation supports screening; final approval requires the reference solver.",
    }
