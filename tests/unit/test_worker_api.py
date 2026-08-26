import asyncio
import json
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile

from flujos import worker_api


def test_worker_health() -> None:
    assert worker_api.health()["status"] == "ok"


def test_capability_registry_uses_only_open_runtime_engines() -> None:
    payload = worker_api.capabilities()
    assert payload["policy"] == "open-source-only"
    assert payload["runtime_dependency_on_commercial_software"] is False
    assert payload["capabilities"]["power_flow"]["status"] == "available"


def test_worker_rejects_unimplemented_study(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_api, "JOBS_ROOT", tmp_path)
    upload = UploadFile(filename="network.csv", file=BytesIO(b"id,type\nB1,bus\n"))
    with pytest.raises(HTTPException, match="aún no disponibles"):
        asyncio.run(worker_api.create_job(json.dumps(["short_circuit"]), [upload]))


def test_worker_accepts_supported_job(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_api, "JOBS_ROOT", tmp_path)
    monkeypatch.setattr(worker_api, "_execute", lambda *_args: None)
    upload = UploadFile(filename="network.csv", file=BytesIO(b"id,type\nB1,bus\n"))
    payload = asyncio.run(worker_api.create_job(json.dumps(["power_flow"]), [upload]))
    assert payload["status"] == "received"
    status = worker_api.get_job(payload["batchId"])
    assert status["batchId"] == payload["batchId"]
    assert status["files"][0]["name"] == "network.csv"


def test_worker_executes_only_after_upload(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_api, "JOBS_ROOT", tmp_path)
    executed = []
    monkeypatch.setattr(worker_api, "_execute", lambda *args: executed.append(args))
    upload = UploadFile(filename="network.csv", file=BytesIO(b"id,type\nB1,bus\n"))
    created = asyncio.run(worker_api.create_job(json.dumps(["power_flow"]), [upload]))

    started = worker_api.execute_job(created["batchId"])

    assert started["status"] == "queued"
    for _ in range(100):
        if executed:
            break
        import time
        time.sleep(0.001)
    assert executed and executed[0][0] == created["batchId"]
    with pytest.raises(HTTPException) as conflict:
        worker_api.execute_job(created["batchId"])
    assert conflict.value.status_code == 409


def test_worker_can_rerun_completed_batch_with_more_modules(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_api, "JOBS_ROOT", tmp_path)
    monkeypatch.setattr(worker_api, "_execute", lambda *_args: None)
    upload = UploadFile(filename="network.csv", file=BytesIO(b"id,type\nB1,bus\n"))
    created = asyncio.run(worker_api.create_job(json.dumps(["power_flow"]), [upload]))
    job_dir = worker_api._job_dir(created["batchId"])
    worker_api._write_status(job_dir, status="completed")

    started = worker_api.execute_job(
        created["batchId"], json.dumps(["power_flow", "pinn_screening"])
    )

    assert started["status"] == "queued"
    assert started["studies"] == ["pinn_screening", "power_flow"]


def test_worker_marks_cyme_upload_incomplete_when_referenced_mdb_is_missing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_api, "JOBS_ROOT", tmp_path)
    descriptor = UploadFile(
        filename="BD_Equipo_V26.txt",
        file=BytesIO(b"[IMPORT MODE]\nToEqMDBPath=D:\\Datos\\BaseDatos2.mdb\n"),
    )

    payload = asyncio.run(worker_api.create_job(json.dumps(["power_flow"]), [descriptor]))

    assert payload["status"] == "incomplete"
    assert payload["missingFiles"] == ["BaseDatos2.mdb"]
    with pytest.raises(HTTPException) as conflict:
        worker_api.execute_job(payload["batchId"])
    assert conflict.value.status_code == 409


def test_worker_detects_missing_cyme_catalog_without_descriptor(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_api, "JOBS_ROOT", tmp_path)
    network = UploadFile(
        filename="RED_030826.txt",
        file=BytesIO(b"[NODE]\nFORMAT_NODE=NodeID,CoordX,CoordY\nN1,0,0\n[SECTION]\nFORMAT_SECTION=SectionID,FromNodeID,ToNodeID\nS1,N1,N2\n"),
    )
    loads = UploadFile(
        filename="CARGA_030826.txt",
        file=BytesIO(b"[LOADS]\nFORMAT_LOADS=SectionID,DeviceNumber\nS1,D1\n"),
    )

    payload = asyncio.run(worker_api.create_job(json.dumps(["power_flow"]), [network, loads]))

    assert payload["status"] == "incomplete"
    assert payload["missingFiles"] == ["Catálogo de equipos CYME (.mdb/.accdb)"]
    assert [layer["status"] for layer in payload["validationLayers"]] == [
        "complete", "complete", "complete", "missing", "blocked"
    ]


def test_worker_accepts_structured_ascii_cyme_equipment_catalog(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_api, "JOBS_ROOT", tmp_path)
    network = UploadFile(filename="RED.txt", file=BytesIO(b"FORMAT_NODE=A\nFORMAT_SECTION=B\n"))
    loads = UploadFile(filename="CARGA.txt", file=BytesIO(b"FORMAT_LOADS=A\n"))
    catalog = UploadFile(
        filename="BD_Equipo.txt",
        file=BytesIO(b"FORMAT_LINE=ID,R1,X1\nFORMAT_CONDUCTOR=ID,R25\n"),
    )

    payload = asyncio.run(
        worker_api.create_job(json.dumps(["power_flow"]), [network, loads, catalog])
    )

    assert payload["status"] == "received"
    catalog_layer = next(layer for layer in payload["validationLayers"] if layer["name"] == "catalog")
    assert catalog_layer["status"] == "complete"
