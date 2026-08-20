"""Contratos comunes para resultados reproducibles de estudios eléctricos."""

from __future__ import annotations

import platform
import sys
from datetime import datetime, timezone
from enum import Enum
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Mapping


class StudyStatus(str, Enum):
    """Estado inequívoco de una ejecución de estudio."""

    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    NOT_AVAILABLE = "not_available"
    NOT_APPLICABLE = "not_applicable"


FINAL_STATUSES = frozenset(status.value for status in StudyStatus)
LEGACY_STATUS_ALIASES: dict[str, StudyStatus] = {
    "ok": StudyStatus.SUCCESS,
    "warning": StudyStatus.PARTIAL,
    "missing_data": StudyStatus.PARTIAL,
    "base_ldf_failed": StudyStatus.FAILED,
    "error": StudyStatus.FAILED,
    "disabled": StudyStatus.NOT_APPLICABLE,
}


def runtime_metadata() -> dict[str, Any]:
    """Metadatos portables que no dependen de una sesión PowerFactory."""
    try:
        package_version = version("flujos")
    except PackageNotFoundError:
        package_version = "unknown"
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "flujos_version": package_version,
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": sys.platform,
    }


def file_sha256(path: Path) -> str | None:
    """Checksum reproducible de una entrada; ``None`` si no existe."""
    if not path.is_file():
        return None
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def infer_status(payload: Mapping[str, Any]) -> StudyStatus:
    """Infiere estado conservador para resultados legados sin ``status``."""
    raw = payload.get("status")
    if raw in FINAL_STATUSES:
        explicit = StudyStatus(str(raw))
        if explicit is StudyStatus.SUCCESS:
            if payload.get("error") or payload.get("ok") is False:
                return StudyStatus.FAILED
            quality = payload.get("data_quality")
            if isinstance(quality, Mapping) and quality.get("complete") is False:
                return StudyStatus.PARTIAL
        return explicit
    if isinstance(raw, str):
        legacy = LEGACY_STATUS_ALIASES.get(raw.strip().lower())
        if legacy is not None:
            return legacy
    if payload.get("error") or payload.get("ok") is False:
        return StudyStatus.FAILED
    # Una etiqueta explícita desconocida no se promueve silenciosamente a éxito.
    if raw not in (None, ""):
        return StudyStatus.PARTIAL
    quality = payload.get("data_quality")
    if isinstance(quality, Mapping) and quality.get("complete") is False:
        return StudyStatus.PARTIAL
    return StudyStatus.SUCCESS


def normalize_study_result(
    payload: Mapping[str, Any] | None,
    *,
    study: str,
    scenario: str,
) -> dict[str, Any]:
    """Normaliza resultados nuevos y legados sin perder campos específicos."""
    result = dict(payload or {})
    status = infer_status(result)
    result["status"] = status.value
    result["ok"] = status is StudyStatus.SUCCESS
    result.setdefault("study", study)
    result.setdefault("scenario", scenario)
    result.setdefault("message", "")
    result.setdefault("records", [])
    result.setdefault("violations", [])
    result.setdefault("warnings", [])
    result.setdefault(
        "data_quality",
        {
            "complete": status is StudyStatus.SUCCESS,
            "records_total": len(result["records"] or []),
            "records_valid": len(result["records"] or []),
            "records_missing": 0,
        },
    )
    result.setdefault("metadata", runtime_metadata())
    if status is StudyStatus.FAILED:
        detail = str(result.get("error") or result.get("message") or "unknown error")
        result["error"] = detail
        result.setdefault("error_detail", {"type": "StudyExecutionError", "detail": detail})
    return result


def make_study_result(
    study: str,
    scenario: str,
    *,
    status: StudyStatus = StudyStatus.SUCCESS,
    message: str = "",
    **extra: Any,
) -> dict[str, Any]:
    """Construye un resultado válido usando el contrato común."""
    return normalize_study_result(
        {"status": status.value, "message": message, **extra},
        study=study,
        scenario=scenario,
    )
