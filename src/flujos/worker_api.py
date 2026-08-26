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

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from flujos.automatic_pipeline import INPUT_EXTENSIONS, run_automatic_pipeline
from flujos.ingestion import ConsolidationError, consolidate_inputs
from flujos.capabilities import SUPPORTED_STUDIES, public_capabilities

ROOT = Path(__file__).resolve().parents[2]
JOBS_ROOT = ROOT / "outputs" / "jobs"
UPLOAD_EXTENSIONS = INPUT_EXTENSIONS | {".mdb", ".accdb"}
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
        if Path(name).suffix.lower() not in UPLOAD_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"Formato remoto no soportado: {name}")
        target = destination / name
        with response, target.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        return name, target.stat().st_size
    raise HTTPException(status_code=400, detail="Demasiadas redirecciones remotas")


def _cyme_upload_assessment(input_dir: Path) -> dict[str, Any] | None:
    """Evalúa las capas mínimas de un paquete ASCII CYME antes de ejecutarlo."""
    uploaded = {path.name.lower() for path in input_dir.iterdir() if path.is_file()}
    missing: set[str] = set()
    has_network = False
    has_loads = False
    has_descriptor = False
    has_ascii_catalog = False
    has_embedded_line_configuration = False
    for path in input_dir.glob("*.txt"):
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        upper = text.upper()
        has_network = has_network or ("FORMAT_NODE=" in upper and "FORMAT_SECTION=" in upper)
        has_loads = has_loads or "FORMAT_LOADS=" in upper
        has_embedded_line_configuration = has_embedded_line_configuration or "FORMAT_LINECONFIGURATION=" in upper
        catalog_markers = (
            "FORMAT_LINE=", "FORMAT_CONCENTRICNEUTRALCABLE=", "FORMAT_TRANSFORMER=",
            "FORMAT_CONDUCTOR=", "FORMAT_INDUCTIONMOTOR=", "FORMAT_SYNCHRONOUSMOTOR=",
        )
        has_ascii_catalog = has_ascii_catalog or sum(marker in upper for marker in catalog_markers) >= 2
        if "[IMPORT MODE]" not in upper:
            continue
        has_descriptor = True
        for line in text.splitlines():
            key, separator, value = line.partition("=")
            if not separator or key.strip().lower() not in {"toeqmdbpath", "tonetmdbpath"}:
                continue
            referenced = Path(value.strip().replace("\\", "/")).name
            if referenced and referenced.lower().endswith((".mdb", ".accdb")) and referenced.lower() not in uploaded:
                missing.add(referenced)
    is_cyme = has_network or has_loads or has_descriptor
    if not is_cyme:
        return None
    has_catalog = has_ascii_catalog or any(name.endswith((".mdb", ".accdb")) for name in uploaded)
    can_build_estimated_model = has_network and has_loads and has_embedded_line_configuration
    if (has_network or has_loads) and not has_catalog and not can_build_estimated_model and not missing:
        missing.add("Catálogo de equipos CYME (.mdb/.accdb)")
    layers = [
        {"name": "transfer", "status": "complete", "message": f"{len(uploaded)} archivo(s) almacenado(s)"},
        {"name": "network", "status": "complete" if has_network else "missing", "message": "Topología RED detectada" if has_network else "Falta exportación RED"},
        {"name": "loads", "status": "complete" if has_loads else "missing", "message": "Datos CARGA detectados" if has_loads else "Falta exportación CARGA"},
        {"name": "catalog", "status": "complete" if has_catalog else ("estimated" if can_build_estimated_model else "missing"), "message": "Catálogo ASCII/Access de equipos presente" if has_catalog else ("Parámetros de línea estimados desde LINE CONFIGURATION" if can_build_estimated_model else "Faltan tipos e impedancias de equipos")},
        {"name": "model", "status": "pending" if not missing else "blocked", "message": "Normalización eléctrica pendiente" if not missing else "No se puede construir un modelo calculable"},
    ]
    return {"missing": sorted(missing, key=str.lower), "layers": layers}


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
        artifact_rows = [
            {"name": "Modelo unificado JSON", "url": f"/jobs/{job_id}/artifacts/unified_model.json"},
            {"name": "Resultados técnicos JSON", "url": f"/jobs/{job_id}/artifacts/study_result.json"},
        ]
        planning_studies = (selected_studies or set()) & {
            "recloser_siting", "voltage_regulator_siting", "load_transfer"
        }
        if planning_studies:
            from flujos.planning.open_screening import build_open_planning_screening

            preview_path = job_dir / "network_preview.geojson"
            result_path = job_dir / "study_result.json"
            if not preview_path.is_file():
                raise ValueError("Los estudios de ubicación requieren un modelo geográfico")
            screening = build_open_planning_screening(
                json.loads(preview_path.read_text(encoding="utf-8")),
                json.loads(result_path.read_text(encoding="utf-8")),
                planning_studies,
            )
            screening_path = job_dir / "planning_screening.json"
            screening_path.write_text(
                json.dumps(screening, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            artifact_rows.append({
                "name": "Preselección geográfica de planeamiento",
                "url": f"/jobs/{job_id}/artifacts/{screening_path.name}",
            })
        _write_status(
            job_dir,
            status="completed" if summary["ok"] else "completed_with_warnings",
            progress=100,
            message="Estudios terminados"
            if summary["ok"]
            else "Estudios terminados con diferencias de validación",
            finishedAt=_now(),
            summary=summary,
            artifacts=artifact_rows,
        )
    except Exception as exc:  # el error completo se conserva para auditoría local
        (job_dir / "worker-error.log").write_text(traceback.format_exc(), encoding="utf-8")
        message = str(exc)
        if "buses must be present" in message:
            message = (
                "El archivo no contiene barras/nodos eléctricos utilizables. "
                "En una exportación DGS de PowerFactory, ElmTerm no puede estar vacío."
            )
        elif "::HEADNODES: falta campo id" in message:
            message = (
                "El paquete CYME y su catálogo de equipos fueron reconocidos, pero la etapa de "
                "normalización no pudo construir los identificadores de barra (HEADNODES). "
                "Revise la correspondencia entre los nodos de RED y los equipos de BD_Equipo."
            )
        _write_status(job_dir, status="failed", progress=100, message=message, finishedAt=_now())


@app.get("/health")
def health() -> dict[str, str | int]:
    mongo_status = "disabled"
    try:
        from flujos.mongo_store import get_mongo_store
        store = get_mongo_store()
        mongo_status = "connected" if store and store.ping() else "disabled"
    except Exception:
        mongo_status = "unavailable"
    return {
        "status": "ok",
        "service": "flujos-worker",
        "processId": os.getpid(),
        "pythonExecutable": sys.executable,
        "startedAt": WORKER_STARTED_AT,
        "mongodb": mongo_status,
    }


@app.get("/capabilities")
def capabilities() -> dict[str, Any]:
    """Expone el catálogo integrado sin anunciar módulos aún no ejecutables."""
    return public_capabilities()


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
            if not name or Path(name).suffix.lower() not in UPLOAD_EXTENSIONS:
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
    cyme_assessment = _cyme_upload_assessment(input_dir)
    missing_catalogs = cyme_assessment["missing"] if cyme_assessment else []
    if missing_catalogs:
        status = _write_status(
            job_dir,
            status="incomplete",
            progress=100,
            message=(
                "Carga incompleta: faltan catálogos CYME requeridos: "
                + ", ".join(missing_catalogs)
            ),
            missingFiles=missing_catalogs,
            validationLayers=cyme_assessment["layers"],
        )
    elif cyme_assessment:
        unified = consolidate_inputs(
            sorted(input_dir.iterdir(), key=lambda path: path.name.lower()),
            job_dir / "unified_model.json",
            system_id=resolved_system,
            revision=resolved_revision,
            strict=True,
        )
        from flujos.ingestion.cyme_network_builder import build_cyme_geojson, build_cyme_network_model

        try:
            model = build_cyme_network_model(unified)
            preview = build_cyme_geojson(unified)
            (job_dir / "network_preview.geojson").write_text(
                json.dumps(preview, ensure_ascii=False), encoding="utf-8"
            )
        except ConsolidationError:
            status = _write_status(job_dir, validationLayers=cyme_assessment["layers"])
        else:
            layers = [
                {**layer, "status": "complete", "message": f"Modelo construido: {len(model.buses)} barras y {len(model.lines)} tramos"}
                if layer["name"] == "model" else layer
                for layer in cyme_assessment["layers"]
            ]
            feeder_validation = preview.get("feeder_validation", {})
            layers.append({
                "name": "feeders",
                "status": "complete" if feeder_validation.get("ok") else "blocked",
                "message": f"{feeder_validation.get('continuous_feeders', 0)} alimentadores continuos; {feeder_validation.get('tie_count', 0)} amarres separados",
            })
            status = _write_status(
                job_dir,
                progress=15,
                message="Modelo construido; revise el plano antes de ejecutar estudios",
                validationLayers=layers,
                modelReady=True,
            )
    return {"ok": True, "batchId": job_id, **status}


@app.post("/jobs/{job_id}/execute", status_code=202)
def execute_job(
    job_id: str,
    studies: Annotated[str, Form()] = "",
) -> dict[str, Any]:
    job_dir = _job_dir(job_id)
    path = job_dir / "status.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Trabajo inexistente")
    current = json.loads(path.read_text(encoding="utf-8"))
    preview_path = job_dir / "network_preview.geojson"
    if preview_path.is_file():
        preview = json.loads(preview_path.read_text(encoding="utf-8"))
        validation = preview.get("feeder_validation")
        if validation and not validation.get("ok"):
            raise HTTPException(status_code=409, detail="La continuidad de los alimentadores no está validada")
    executable_states = {"received", "completed", "completed_with_warnings", "failed"}
    if current.get("status") not in executable_states:
        raise HTTPException(
            status_code=409,
            detail=f"El lote no está listo para ejecutar (estado: {current.get('status')})",
        )
    try:
        selected = set(json.loads(studies)) if studies else set(current.get("studies") or [])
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
    status = _write_status(
        job_dir,
        status="queued",
        progress=10,
        message="Ejecución solicitada",
        executionRequestedAt=_now(),
        studies=sorted(selected),
    )
    threading.Thread(
        target=_execute,
        args=(job_id, current.get("systemId"), current.get("revision"), selected),
        daemon=True,
    ).start()
    return {"ok": True, "batchId": job_id, **status}


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job_dir = _job_dir(job_id)
    path = job_dir / "status.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Trabajo inexistente")
    current = json.loads(path.read_text(encoding="utf-8"))
    if current.get("status") in {"queued", "validating", "running"} and str(
        current.get("updatedAt") or ""
    ) < WORKER_STARTED_AT:
        current = _write_status(
            job_dir,
            status="received",
            progress=15 if (job_dir / "unified_model.json").is_file() else 5,
            message="Ejecución interrumpida; el modelo permanece disponible para revisar y ejecutar",
            modelReady=(job_dir / "unified_model.json").is_file(),
        )
    # Reevalúa lotes incompletos con las reglas vigentes; permite recuperar
    # automáticamente catálogos ASCII que antes sólo se reconocían como MDB.
    if current.get("status") == "incomplete":
        assessment = _cyme_upload_assessment(job_dir / "inputs")
        if assessment and not assessment["missing"]:
            current = _write_status(
                job_dir,
                status="received",
                progress=5,
                message="Lote CYME completo y listo para normalizar",
                missingFiles=[],
                validationLayers=assessment["layers"],
            )
    preview_path = job_dir / "network_preview.geojson"
    layers = list(current.get("validationLayers") or [])
    if preview_path.is_file() and not any(layer.get("name") == "feeders" for layer in layers):
        validation = json.loads(preview_path.read_text(encoding="utf-8")).get("feeder_validation") or {}
        if validation:
            layers.append({
                "name": "feeders",
                "status": "complete" if validation.get("ok") else "blocked",
                "message": f"{validation.get('continuous_feeders', 0)} de {validation.get('active_feeders', 0)} alimentadores continuos; {validation.get('tie_count', 0)} amarres separados",
            })
            current = {**current, "validationLayers": layers}
    return {"ok": True, "batchId": job_id, **current}


@app.get("/jobs/{job_id}/results-summary")
def results_summary(job_id: str) -> dict[str, Any]:
    path = _job_dir(job_id) / "study_result.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Resultados aún no disponibles")
    result = json.loads(path.read_text(encoding="utf-8"))
    network = result.get("network", {})
    # Compatibilidad con resultados creados antes de que la calidad del
    # catálogo se incluyera en study_result.json.
    if not network.get("parameter_quality"):
        status_path = _job_dir(job_id) / "status.json"
        status = json.loads(status_path.read_text(encoding="utf-8")) if status_path.is_file() else {}
        catalog = next((item for item in status.get("validationLayers", []) if item.get("name") == "catalog"), {})
        network = {**network, "parameter_quality": "estimated_without_equipment_catalog" if catalog.get("status") == "estimated" else "provided"}
    thermal_ratings_verified = network.get("parameter_quality") != "estimated_without_equipment_catalog"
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
        ) if thermal_ratings_verified else []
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
            "thermal_ratings_verified": thermal_ratings_verified,
            "thermal_note": None if thermal_ratings_verified else (
                "Cargabilidad térmica no evaluada: faltan las ampacidades del catálogo CYME. "
                "Los parámetros eléctricos e intensidades son de cribado, no límites operativos."
            ),
        }
    validation = result.get("cross_validation", {})
    return {
        "network": network,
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
    preview_path = job_dir / "network_preview.geojson"
    unified_path = job_dir / "unified_model.json"
    if not preview_path.is_file() and unified_path.is_file():
        unified = json.loads(unified_path.read_text(encoding="utf-8"))
        datasets = unified.get("datasets", {})
        if any(name.upper().endswith("::SECTION") for name in datasets):
            from flujos.ingestion.cyme_network_builder import build_cyme_geojson

            preview_path.write_text(
                json.dumps(build_cyme_geojson(unified), ensure_ascii=False), encoding="utf-8"
            )
    result_path = job_dir / "study_result.json"
    if preview_path.is_file():
        preview = json.loads(preview_path.read_text(encoding="utf-8"))
        if result_path.is_file():
            result = json.loads(result_path.read_text(encoding="utf-8"))
            solver = result.get("solvers", {}).get("pandapower", {})
            buses = {str(item.get("bus_id")): item for item in solver.get("buses", [])}
            lines = {str(item.get("line_id")): item for item in solver.get("lines", [])}
            for feature in preview.get("features", []):
                properties = feature.setdefault("properties", {})
                identifier = str(properties.get("id") or feature.get("id") or "")
                if properties.get("element_type") == "bus" and identifier in buses:
                    properties.update(buses[identifier])
                elif identifier in lines:
                    properties.update(lines[identifier])
            preview["stage"] = "calculated_model"
            preview["calculation_results"] = True
        return preview
    cache_path = job_dir / "network_routed.geojson"
    if cache_path.is_file():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    dgs_files = list((job_dir / "inputs").glob("*.dgs"))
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


@app.put("/jobs/{job_id}/network.geojson")
def save_network_geojson(job_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Persiste las ediciones manuales del plano sin perder su identidad eléctrica."""
    job_dir = _job_dir(job_id)
    if not (job_dir / "status.json").is_file():
        raise HTTPException(status_code=404, detail="Trabajo inexistente")
    if payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
        raise HTTPException(status_code=400, detail="Se requiere un GeoJSON FeatureCollection")
    if len(payload["features"]) > 250_000:
        raise HTTPException(status_code=413, detail="El plano supera el límite de elementos")
    payload["stage"] = "manually_edited_model"
    payload["manual_edit_updated_at"] = _now()
    destination = job_dir / "network_preview.geojson"
    temporary = destination.with_suffix(".geojson.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temporary.replace(destination)
    mongodb = "disabled"
    mongo_revision = None
    try:
        from flujos.mongo_store import get_mongo_store
        store = get_mongo_store()
        if store:
            mongo_revision = store.save_network(job_id, payload)
            mongodb = "saved"
    except Exception as exc:
        mongodb = f"unavailable: {exc}"
    return {"ok": True, "features": len(payload["features"]), "updatedAt": payload["manual_edit_updated_at"], "storage": {"local": "saved", "mongodb": mongodb, "mongo_revision": mongo_revision}}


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
