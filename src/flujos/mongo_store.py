"""Persistencia MongoDB/GridFS opcional para modelos eléctricos grandes."""

from __future__ import annotations

import gzip
import json
import os
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any


class MongoStore:
    def __init__(self, uri: str, database: str = "flujos") -> None:
        from gridfs import GridFS
        from pymongo import MongoClient

        self.client = MongoClient(uri, serverSelectionTimeoutMS=1500, connectTimeoutMS=1500)
        self.database = self.client[database]
        self.fs = GridFS(self.database, collection="network_models")
        self.models = self.database["model_revisions"]
        self.jobs = self.database["jobs"]
        self.feeders = self.database["feeders"]
        self.buses = self.database["buses"]
        self.branches = self.database["branches"]
        self.equipment = self.database["equipment"]
        self.study_runs = self.database["study_runs"]
        self.audit_log = self.database["audit_log"]
        self.schema_versions = self.database["schema_versions"]
        self.models.create_index([("job_id", 1), ("created_at", -1)])
        self.jobs.create_index("job_id", unique=True)
        self.feeders.create_index([("job_id", 1), ("feeder_id", 1)], unique=True)
        self.buses.create_index([("job_id", 1), ("element_id", 1)], unique=True)
        self.buses.create_index([("job_id", 1), ("feeder_id", 1)])
        self.buses.create_index([("geometry", "2dsphere")])
        self.branches.create_index([("job_id", 1), ("element_id", 1)], unique=True)
        self.branches.create_index([("job_id", 1), ("feeder_id", 1), ("network_role", 1)])
        self.branches.create_index("from_bus")
        self.branches.create_index("to_bus")
        self.equipment.create_index([("job_id", 1), ("element_id", 1)], unique=True)
        self.equipment.create_index([("job_id", 1), ("feeder_id", 1), ("element_type", 1)])
        self.study_runs.create_index([("job_id", 1), ("created_at", -1)])
        self.audit_log.create_index([("job_id", 1), ("created_at", -1)])
        self.schema_versions.update_one(
            {"name": "electrical_network"},
            {"$set": {"version": 1, "collections": ["jobs", "model_revisions", "feeders", "buses", "branches", "equipment", "study_runs", "audit_log"], "updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    def ping(self) -> bool:
        self.client.admin.command("ping")
        return True

    def save_network(self, job_id: str, payload: dict[str, Any]) -> str:
        created_at = datetime.now(timezone.utc)
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        compressed = gzip.compress(encoded, compresslevel=6)
        file_id = self.fs.put(
            compressed,
            filename=f"{job_id}-{created_at.isoformat()}.geojson.gz",
            content_type="application/gzip",
            metadata={"job_id": job_id, "schema": "flujos.network-geojson", "features": len(payload.get("features", []))},
        )
        revision = self.models.insert_one({"job_id": job_id, "gridfs_id": file_id, "created_at": created_at, "features": len(payload.get("features", [])), "stage": payload.get("stage"), "status": "staging"})
        revision_id = str(revision.inserted_id)
        counts = self._replace_structured(job_id, revision_id, payload, created_at)
        self.models.update_one({"_id": revision.inserted_id}, {"$set": {"status": "ready", "counts": counts}})
        self.jobs.update_one({"job_id": job_id}, {"$set": {"latest_network_gridfs_id": file_id, "latest_revision_id": revision.inserted_id, "updated_at": created_at, "counts": counts}}, upsert=True)
        self.audit_log.insert_one({"job_id": job_id, "revision_id": revision_id, "action": "network_snapshot_saved", "created_at": created_at, "counts": counts})
        return str(file_id)

    @staticmethod
    def _insert_batches(collection: Any, documents: list[dict[str, Any]], size: int = 5_000) -> None:
        for offset in range(0, len(documents), size):
            collection.insert_many(documents[offset : offset + size], ordered=False)

    def _replace_structured(self, job_id: str, revision_id: str, payload: dict[str, Any], created_at: datetime) -> dict[str, int]:
        """Materializa el último modelo en colecciones consultables e indexadas."""
        feeder_docs = [{"job_id": job_id, "revision_id": revision_id, "feeder_id": item.get("id"), "source_node": item.get("source_node"), "color": item.get("color"), "status": item.get("status"), "counts": {key: item.get(key) for key in ("nodes", "branches", "terminal_branches", "loads")}, "updated_at": created_at} for item in payload.get("feeders", [])]
        buses: list[dict[str, Any]] = []
        branches: list[dict[str, Any]] = []
        equipment: list[dict[str, Any]] = []
        for feature in payload.get("features", []):
            properties = dict(feature.get("properties") or {})
            element_id = str(properties.get("id") or feature.get("id") or "")
            element_type = str(properties.get("element_type") or "unknown")
            document = {"job_id": job_id, "revision_id": revision_id, "element_id": element_id, "element_type": element_type, "feeder_id": properties.get("feeder_id"), "geometry": feature.get("geometry"), "properties": properties, "updated_at": created_at}
            if element_type in {"bus", "external_grid"}:
                buses.append(document)
            elif element_type in {"line", "cable", "transformer"} or feature.get("geometry", {}).get("type") == "LineString":
                document.update({"from_bus": properties.get("from_bus"), "to_bus": properties.get("to_bus"), "network_role": properties.get("network_role"), "in_service": properties.get("in_service", True)})
                branches.append(document)
            else:
                document.update({"bus": properties.get("bus"), "in_service": properties.get("in_service", True)})
                equipment.append(document)
        for collection in (self.feeders, self.buses, self.branches, self.equipment):
            collection.delete_many({"job_id": job_id})
        self._insert_batches(self.feeders, feeder_docs)
        self._insert_batches(self.buses, buses)
        self._insert_batches(self.branches, branches)
        self._insert_batches(self.equipment, equipment)
        return {"feeders": len(feeder_docs), "buses": len(buses), "branches": len(branches), "equipment": len(equipment), "features": len(payload.get("features", []))}

    def load_network(self, job_id: str) -> dict[str, Any] | None:
        record = self.jobs.find_one({"job_id": job_id}, {"latest_network_gridfs_id": 1})
        if not record or not record.get("latest_network_gridfs_id"):
            return None
        return json.loads(gzip.decompress(self.fs.get(record["latest_network_gridfs_id"]).read()).decode("utf-8"))


@lru_cache(maxsize=1)
def get_mongo_store() -> MongoStore | None:
    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017").strip()
    return MongoStore(uri, os.getenv("MONGODB_DATABASE", "flujos"))
