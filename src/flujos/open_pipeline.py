"""Orquestación de producción sin PowerFactory."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flujos.ingestion import build_network_model, network_to_pinn_inputs
from flujos.solvers import (
    GridlabdSolver,
    PandapowerSolver,
    ValidationTolerance,
    compare_power_flows,
)
from flujos.solvers.base import PowerFlowResult


def run_open_pipeline(
    unified_model: str | Path,
    output: str | Path,
    *,
    gridlabd_executable: str = "gridlabd",
    tolerance: ValidationTolerance | None = None,
) -> dict[str, Any]:
    """Ejecuta dos solvers abiertos y guarda resultados neutrales auditables."""
    model = build_network_model(unified_model)
    pandapower = PandapowerSolver().solve_power_flow(model)
    if len(model.buses) > 10_000:
        gridlabd = PowerFlowResult(
            solver="gridlab-d",
            converged=False,
            buses=(),
            lines=(),
            metadata={"status": "deferred", "reason": "large_network_over_10000_buses"},
        )
    else:
        gridlabd = GridlabdSolver(executable=gridlabd_executable).solve_power_flow(model)
    validation = compare_power_flows(
        pandapower,
        gridlabd,
        tolerance or ValidationTolerance(require_line_coverage=False),
    )
    payload = {
        "schema": "flujos.open-study-result",
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "network": {
            "name": model.name,
            "revision": model.metadata.get("revision"),
            "source_sha256": model.metadata.get("source_sha256"),
            "parameter_quality": model.metadata.get("parameter_quality", "provided"),
            "line_parameter_assumption": model.metadata.get("line_parameter_assumption"),
            "counts": {
                "buses": len(model.buses),
                "lines": len(model.lines),
                "transformers": len(model.transformers),
                "loads": len(model.loads),
                "generators": len(model.generators),
                "external_grids": len(model.external_grids),
            },
        },
        "solvers": {
            "pandapower": asdict(pandapower),
            "gridlabd": asdict(gridlabd),
        },
        "cross_validation": validation,
        "pinn_inputs": network_to_pinn_inputs(model),
        "production_ready": bool(validation["ok"]),
    }
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
