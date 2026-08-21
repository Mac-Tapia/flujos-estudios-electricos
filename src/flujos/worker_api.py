"""API local persistente que ejecuta lotes cargados desde la interfaz."""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import threading
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import unquote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from flujos.automatic_pipeline import INPUT_EXTENSIONS, run_automatic_pipeline

ROOT = Path(__file__).resolve().parents[2]
JOBS_ROOT = ROOT / "outputs" / "jobs"
SUPPORTED_STUDIES = {"power_flow", "pinn_screening", "pide"}
REMOTE_HOSTS = {
    "drive.google.com",
    "docs.google.com",
    "dropbox.com",
    "dropboxusercontent.com",
    "onedrive.live.com",
    "1drv.ms",
    "blob.core.windows.net",
    "amazonaws.com",
    "r2.cloudflarestorage.com",
}

app = FastAPI(title="FLUJOS Compute Worker", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


WORKER_STARTED_AT = _now()


def _job_dir(job_id: str) -> Path:
    try:
        parsed = str(uuid.UUID(job_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Trabajo inexistente") from exc
    return JOBS_ROOT / parsed


def _write_status(job_dir: Path, **values: Any) -> dict[str, Any]:
    path = job_dir / "status.json"
    current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    current.update(values, updatedAt=_now())
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return current


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def _validate_remote(raw: str) -> str:
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not any(
        host == item or host.endswith(f".{item}") for item in REMOTE_HOSTS
    ):
        raise HTTPException(status_code=400, detail="URL HTTPS o proveedor de nube no permitido")
    return raw


def _download_remote(raw: str, destination: Path) -> tuple[str, int]:
    opener = build_opener(_NoRedirect)
    current = _validate_remote(raw)
    for _ in range(4):
        try:
            response = opener.open(
                Request(current, headers={"User-Agent": "FLUJOS/1.0"}), timeout=30
            )
        except Exception as exc:
            # urllib representa las redirecciones bloqueadas como HTTPError con cabeceras.
            location = (
                getattr(exc, "headers", {}).get("Location")
                if getattr(exc, "headers", None)
                else None
            )
            code = getattr(exc, "code", 0)
            if code in {301, 302, 303, 307, 308} and location:
                current = _validate_remote(location)
                continue
            raise HTTPException(
                status_code=400, detail=f"No se pudo descargar el archivo remoto: {exc}"
            ) from exc
        name = Path(unquote(urlparse(current).path)).name or "remote.zip"
        if Path(name).suffix.lower() not in INPUT_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"Formato remoto no soportado: {name}")
        target = destination / name
        with response, target.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        return name, target.stat().st_size
    raise HTTPException(status_code=400, detail="Demasiadas redirecciones remotas")


def _execute(
    job_id: str,
    system_id: str | None,
    revision: str | None,
    selected_studies: set[str] | None = None,
) -> None:
    job_dir = _job_dir(job_id)
    try:
        if selected_studies == {"pide"}:
            from flujos.pide.io import export_plan, load_study_input
            from flujos.pide.planner import build_pide_plan

            inputs = list((job_dir / "inputs").glob("*.json"))
            if len(inputs) != 1:
                raise ValueError("El estudio PIDE exige exactamente un archivo JSON de entrada")
            _write_status(
                job_dir, status="validating", progress=20, message="Validando evidencia PIDE"
            )
            plan = build_pide_plan(load_study_input(inputs[0]))
            artifacts = export_plan(plan, job_dir)
            artifact_rows = [
                {
                    "name": "Resultado PIDE JSON",
                    "url": f"/jobs/{job_id}/artifacts/{Path(artifacts['json']).name}",
                },
                {
                    "name": "Formatos PIDE 01-15",
                    "url": f"/jobs/{job_id}/artifacts/{Path(artifacts['formats_workbook']).name}",
                },
                {
                    "name": "Informe PIDE integrado",
                    "url": f"/jobs/{job_id}/artifacts/{Path(artifacts['integrated_report']).name}",
                },
                {
                    "name": "Manifiesto documental",
                    "url": f"/jobs/{job_id}/artifacts/{Path(artifacts['document_manifest']).name}",
                },
            ]
            _write_status(
                job_dir,
                status="completed" if plan["status"] == "complete" else "completed_with_warnings",
                progress=100,
                message="PIDE preparado"
                if plan["status"] == "complete"
                else "PIDE preparado con evidencia pendiente",
                finishedAt=_now(),
                summary={
                    "status": plan["status"],
                    "section_status": plan["section_status"],
                    "missing_deliverables": plan["deliverables"]["missing"],
                },
                artifacts=artifact_rows,
            )
            return
        _write_status(
            job_dir, status="validating", progress=20, message="Validando y consolidando entradas"
        )
        _write_status(
            job_dir, status="running", progress=45, message="Ejecutando pandapower y GridLAB-D"
        )
        summary = run_automatic_pipeline(
            input_directory=job_dir / "inputs",
            unified_output=job_dir / "unified_model.json",
            result_output=job_dir / "study_result.json",
            system_id=system_id or None,
            revision=revision or None,
        )
        _write_status(
            job_dir,
            status="completed" if summary["ok"] else "completed_with_warnings",
            progress=100,
            message="Estudios terminados"
            if summary["ok"]
            else "Estudios terminados con diferencias de validación",
            finishedAt=_now(),
            summary=summary,
            artifacts=[
                {
                    "name": "Modelo unificado JSON",
                    "url": f"/jobs/{job_id}/artifacts/unified_model.json",
                },
                {
                    "name": "Resultados técnicos JSON",
                    "url": f"/jobs/{job_id}/artifacts/study_result.json",
                },
            ],
        )
    except Exception as exc:  # el error completo se conserva para auditoría local
        (job_dir / "worker-error.log").write_text(traceback.format_exc(), encoding="utf-8")
        message = str(exc)
        if "buses must be present" in message:
            message = (
                "El archivo no contiene barras/nodos eléctricos utilizables. "
                "En una exportación DGS de PowerFactory, ElmTerm no puede estar vacío."
            )
        _write_status(job_dir, status="failed", progress=100, message=message, finishedAt=_now())


@app.get("/health")
def health() -> dict[str, str | int]:
    return {
        "status": "ok",
        "service": "flujos-worker",
        "processId": os.getpid(),
        "pythonExecutable": sys.executable,
        "startedAt": WORKER_STARTED_AT,
    }


@app.post("/jobs", status_code=202)
async def create_job(
    studies: Annotated[str, Form()],
    files: Annotated[list[UploadFile] | None, File()] = None,
    url: Annotated[str, Form()] = "",
    systemId: Annotated[str, Form()] = "",
    revision: Annotated[str, Form()] = "",
) -> dict[str, Any]:
    try:
        selected = set(json.loads(studies))
    except (json.JSONDecodeError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Selección de estudios inválida") from exc
    if not selected or not selected <= SUPPORTED_STUDIES:
        unavailable = sorted(selected - SUPPORTED_STUDIES)
        raise HTTPException(
            status_code=400,
            detail=f"Estudios aún no disponibles en el motor abierto: {', '.join(unavailable)}",
        )
    if "pide" in selected and selected != {"pide"}:
        raise HTTPException(status_code=400, detail="PIDE debe ejecutarse como lote independiente")
    if not files and not url.strip():
        raise HTTPException(status_code=400, detail="No se recibieron archivos")

    job_id = str(uuid.uuid4())
    job_dir = JOBS_ROOT / job_id
    input_dir = job_dir / "inputs"
    input_dir.mkdir(parents=True, exist_ok=False)
    saved = []
    try:
        for upload in files or []:
            name = Path(upload.filename or "").name
            if not name or Path(name).suffix.lower() not in INPUT_EXTENSIONS:
                raise HTTPException(status_code=400, detail=f"Formato no soportado: {name}")
            destination = input_dir / name
            with destination.open("wb") as target:
                shutil.copyfileobj(upload.file, target, length=1024 * 1024)
            if destination.stat().st_size == 0:
                raise HTTPException(status_code=400, detail=f"Archivo vacío: {name}")
            saved.append({"name": name, "size": destination.stat().st_size})
        if url.strip():
            name, size = _download_remote(url.strip(), input_dir)
            saved.append({"name": name, "size": size})
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise

    status = _write_status(
        job_dir,
        jobId=job_id,
        status="received",
        progress=5,
        message="Lote recibido por el trabajador",
        createdAt=_now(),
        files=saved,
        studies=sorted(selected),
    )
    resolved_system = systemId.strip() or f"SYS-{job_id[:8].upper()}"
    resolved_revision = revision.strip() or f"R-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    status = _write_status(
        job_dir,
        systemId=resolved_system,
        revision=resolved_revision,
        identitySource="user" if systemId.strip() and revision.strip() else "generated_fallback",
    )
    threading.Thread(
        target=_execute,
        args=(job_id, resolved_system, resolved_revision, selected),
        daemon=True,
    ).start()
    return {"ok": True, "batchId": job_id, **status}


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    path = _job_dir(job_id) / "status.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Trabajo inexistente")
    return {"ok": True, "batchId": job_id, **json.loads(path.read_text(encoding="utf-8"))}


@app.get("/jobs/{job_id}/results-summary")
def results_summary(job_id: str) -> dict[str, Any]:
    path = _job_dir(job_id) / "study_result.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Resultados aún no disponibles")
    result = json.loads(path.read_text(encoding="utf-8"))
    solvers: dict[str, Any] = {}
    for name, solver in result.get("solvers", {}).items():
        buses = [
            item
            for item in solver.get("buses", [])
            if math.isfinite(float(item.get("voltage_pu", math.nan)))
        ]
        lines = [
            item
            for item in solver.get("lines", [])
            if math.isfinite(float(item.get("loading_percent", math.nan)))
        ]
        ordered_buses = sorted(buses, key=lambda item: float(item["voltage_pu"]))
        ordered_lines = sorted(
            lines, key=lambda item: float(item["loading_percent"]), reverse=True
        )
        solvers[name] = {
            "converged": bool(solver.get("converged")),
            "bus_count": len(buses),
            "line_count": len(lines),
            "min_voltage_pu": float(ordered_buses[0]["voltage_pu"])
            if ordered_buses
            else None,
            "max_voltage_pu": float(ordered_buses[-1]["voltage_pu"])
            if ordered_buses
            else None,
            "max_loading_percent": float(ordered_lines[0]["loading_percent"])
            if ordered_lines
            else None,
            "lowest_voltage_buses": ordered_buses[:10],
            "highest_loaded_lines": ordered_lines[:10],
            "metadata": solver.get("metadata", {}),
        }
    validation = result.get("cross_validation", {})
    return {
        "network": result.get("network", {}),
        "solvers": solvers,
        "validation": {
            "ok": bool(validation.get("ok")),
            "status": validation.get("status"),
            "issue_count": len(validation.get("issues", [])),
            "coverage": validation.get("coverage", {}),
            "tolerances": validation.get("tolerances", {}),
            "approval_allowed": bool(validation.get("approval_allowed")),
            "note": validation.get("note"),
        },
        "production_ready": bool(result.get("production_ready")),
    }


@app.get("/jobs/{job_id}/network.geojson")
def network_geojson(job_id: str) -> dict[str, Any]:
    job_dir = _job_dir(job_id)
    cache_path = job_dir / "network_routed.geojson"
    if cache_path.is_file():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    dgs_files = list((job_dir / "inputs").glob("*.dgs"))
    result_path = job_dir / "study_result.json"
    if len(dgs_files) != 1 or not result_path.is_file():
        raise HTTPException(status_code=404, detail="Plano DGS aún no disponible")
    from flujos.ingestion.consolidator import _read_dgs_ascii
    from flujos.ingestion.dgs_network_builder import build_dgs_geojson
    from flujos.norms import load_norms

    result = json.loads(result_path.read_text(encoding="utf-8"))
    pandapower = result.get("solvers", {}).get("pandapower", {})
    buses = {str(item["bus_id"]): item for item in pandapower.get("buses", [])}
    lines = {str(item["line_id"]): item for item in pandapower.get("lines", [])}
    profile = load_norms()
    criteria = profile.criteria("normal")
    geojson = build_dgs_geojson(
        _read_dgs_ascii(dgs_files[0]),
        bus_results=buses,
        line_results=lines,
        normative={
            "profile": profile.key,
            "operational_state": "normal",
            "voltage_min_pu": criteria.voltage_default.min,
            "voltage_max_pu": criteria.voltage_default.max,
            "loading_max_percent": criteria.loading_line_max,
            "normative": criteria.normative,
            "references": profile.references,
        },
    )
    try:
        from flujos.geo.street_routing import route_geojson_on_streets

        geojson = route_geojson_on_streets(
            geojson, graph_cache=job_dir / "osm_street_graph.graphml"
        )
    except Exception as exc:
        geojson["routing"] = {
            "source": "OpenStreetMap",
            "status": "unavailable",
            "error": str(exc),
            "note": "Se conservan coordenadas DGS originales; no se inventaron rutas.",
        }
    geojson["normative"] = {
        "profile": profile.key,
        "label": profile.label,
        "operational_state": "normal",
        "voltage_min_pu": criteria.voltage_default.min,
        "voltage_max_pu": criteria.voltage_default.max,
        "loading_max_percent": criteria.loading_line_max,
        "normative": criteria.normative,
        "references": profile.references,
    }
    cache_path.write_text(json.dumps(geojson, ensure_ascii=False), encoding="utf-8")
    return geojson


@app.get("/jobs/{job_id}/artifacts/{filename}")
def artifact(job_id: str, filename: str) -> FileResponse:
    allowed = {
        "unified_model.json",
        "study_result.json",
        "pide_result.json",
        "pide_formatos_01_15.xlsx",
        "pide_informe_integrado.pdf",
        "document_manifest.json",
    }
    if filename not in allowed:
        raise HTTPException(status_code=404, detail="Artefacto inexistente")
    path = _job_dir(job_id) / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Artefacto aún no disponible")
    media_types = {
        ".json": "application/json",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pdf": "application/pdf",
    }
    return FileResponse(
        path, filename=filename, media_type=media_types.get(path.suffix, "application/octet-stream")
    )
