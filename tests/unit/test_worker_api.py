import asyncio
import json
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile

from flujos import worker_api


def test_worker_health() -> None:
    assert worker_api.health()["status"] == "ok"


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
