"""Adaptador del contrato exportado por ComLdf al resultado neutral."""

from __future__ import annotations

from math import isfinite
from typing import Any, Mapping

from flujos.contracts import StudyStatus, infer_status
from flujos.solvers.base import BusResult, LineResult, PowerFlowResult


def powerfactory_result_to_neutral(payload: Mapping[str, Any]) -> PowerFlowResult:
    """Convierte solo resultados convergentes y completos; nunca imputa valores."""
    status = infer_status(payload)
    summary = payload.get("summary")
    converged = isinstance(summary, Mapping) and summary.get("converged") is True
    if status not in {StudyStatus.SUCCESS, StudyStatus.PARTIAL} or not converged:
        raise ValueError("PowerFactory load-flow result is not converged")
    buses: list[BusResult] = []
    lines: list[LineResult] = []
    for raw in payload.get("records") or []:
        if not isinstance(raw, Mapping) or raw.get("out_of_service") is True:
            continue
        name = str(raw.get("element") or "").strip()
        if not name:
            continue
        if raw.get("class") == "ElmTerm":
            voltage, angle = raw.get("u_pu"), raw.get("phi_deg")
            if not isinstance(voltage, (int, float)) or not isfinite(float(voltage)):
                raise ValueError(f"incomplete PowerFactory bus result: {name}")
            if not isinstance(angle, (int, float)) or not isfinite(float(angle)):
                raise ValueError(f"incomplete PowerFactory bus result: {name}")
            buses.append(BusResult(name, float(voltage), float(angle)))
        elif raw.get("class") == "ElmLne":
            loading = raw.get("loading_pct")
            if not isinstance(loading, (int, float)) or not isfinite(float(loading)):
                raise ValueError(f"incomplete PowerFactory line result: {name}")
            lines.append(LineResult(name, float(loading)))
    if not buses:
        raise ValueError("PowerFactory result contains no valid buses")
    return PowerFlowResult(
        solver="powerfactory.ComLdf",
        converged=True,
        buses=tuple(buses),
        lines=tuple(lines),
        metadata={"status": status.value, "scenario": str(payload.get("scenario") or "")},
    )
