"""Orquestador transaccional de todo el flujo abierto."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from flujos.ingestion import ConsolidationError, consolidate_inputs
from flujos.open_pipeline import run_open_pipeline

INPUT_EXTENSIONS = {
    ".csv",
    ".txt",
    ".xls",
    ".xlsx",
    ".json",
    ".geojson",
    ".xml",
    ".dgs",
    ".gpkg",
    ".zip",
}


def discover_inputs(directory: str | Path) -> list[Path]:
    """Descubre entradas admitidas en orden reproducible, sin tomar salidas previas."""
    root = Path(directory).resolve()
    if not root.is_dir():
        raise ConsolidationError(f"Directorio de entrada inexistente: {root}")
    paths = sorted(
        (
            path
            for path in root.iterdir()
            if path.is_file() and path.suffix.lower() in INPUT_EXTENSIONS
        ),
        key=lambda path: path.name.lower(),
    )
    if not paths:
        raise ConsolidationError(f"No hay archivos soportados en {root}")
    return paths


def run_automatic_pipeline(
    *,
    input_directory: str | Path,
    unified_output: str | Path,
    result_output: str | Path,
    system_id: str | None = None,
    revision: str | None = None,
    gridlabd_executable: str = "gridlabd",
) -> dict[str, Any]:
    """Descubre, consolida, modela, simula y valida en una sola llamada."""
    inputs: Iterable[Path] = discover_inputs(input_directory)
    unified = consolidate_inputs(
        inputs,
        unified_output,
        system_id=system_id,
        revision=revision,
        strict=True,
    )
    result = run_open_pipeline(
        unified_output,
        result_output,
        gridlabd_executable=gridlabd_executable,
    )
    return {
        "ok": bool(result["production_ready"]),
        "system_id": unified["system_id"],
        "revision": unified["revision"],
        "sources": unified["validation"]["source_count"],
        "unified_output": str(Path(unified_output).resolve()),
        "result_output": str(Path(result_output).resolve()),
        "cross_validation": result["cross_validation"],
    }
