"""Validación de resultados contra un caso base (golden) conocido."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

APPROVED_REFERENCE_STATUS = "approved"


class ReferenceNotApproved(ValueError):
    """La captura existe, pero todavía no es un golden técnicamente aprobado."""


def reference_readiness(
    payload: dict[str, Any],
    *,
    expected_project: str | None = None,
) -> dict[str, Any]:
    """Valida estructura, trazabilidad y aprobación de una referencia golden."""
    missing: list[str] = []
    if not payload.get("schema_version"):
        missing.append("schema_version")
    project = str(payload.get("project") or "").strip()
    if not project:
        missing.append("project")
    if expected_project and project != expected_project:
        missing.append(f"project_mismatch:{project!r}!={expected_project!r}")
    scenarios = payload.get("scenarios")
    if not isinstance(scenarios, dict) or not scenarios:
        missing.append("scenarios")
    metadata = payload.get("metadata")
    if not isinstance(metadata, dict):
        missing.append("metadata")
    else:
        for key in ("generated_at_utc", "python_version", "norms_sha256"):
            if not metadata.get(key):
                missing.append(f"metadata.{key}")
    status = str(payload.get("reference_status") or "missing")
    approved = status == APPROVED_REFERENCE_STATUS
    review = payload.get("technical_review")
    if approved:
        if not isinstance(review, dict):
            missing.append("technical_review")
        else:
            for key in ("reviewer", "reviewed_at_utc", "note"):
                if not str(review.get(key) or "").strip():
                    missing.append(f"technical_review.{key}")
    structurally_valid = not missing
    return {
        "ok": structurally_valid and approved,
        "structurally_valid": structurally_valid,
        "approved": approved,
        "reference_status": status,
        "project": project,
        "missing_or_invalid": missing,
    }


def load_reference(
    path: Path,
    *,
    require_approved: bool = False,
    expected_project: str | None = None,
) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if require_approved:
        readiness = reference_readiness(payload, expected_project=expected_project)
        if not readiness["ok"]:
            raise ReferenceNotApproved(
                "La referencia no está aprobada o no es trazable: "
                + ", ".join(readiness["missing_or_invalid"] or [readiness["reference_status"]])
            )
    return payload


def compare_to_baseline(
    actual: dict[str, Any],
    baseline: dict[str, Any],
    *,
    tolerance: float = 1e-3,
    relative_tolerance: float = 1e-4,
    keys: tuple[str, ...] = ("u_pu", "loading_pct", "ikss_ka"),
) -> dict[str, Any]:
    """
    Compara records actuales vs baseline por (scenario, study, element).
    Descarta errores de mapeo de atributos si hay desviaciones grandes.
    """
    duplicate_keys: list[str] = []

    def index(payload: dict[str, Any]) -> dict[tuple[str, str, str], dict[str, Any]]:
        out: dict[tuple[str, str, str], dict[str, Any]] = {}
        for scenario, studies in (payload.get("scenarios") or {}).items():
            for study, block in (studies or {}).items():
                if not isinstance(block, dict):
                    continue
                for rec in block.get("records") or []:
                    if not isinstance(rec, dict):
                        continue
                    elem = str(rec.get("element") or "")
                    record_key = (scenario, study, elem)
                    if record_key in out:
                        duplicate_keys.append(str(record_key))
                    out[record_key] = rec
        return out

    a_idx = index(actual)
    b_idx = index(baseline)
    mismatches: list[dict[str, Any]] = []
    missing: list[str] = []

    for key, bref in b_idx.items():
        arec = a_idx.get(key)
        if arec is None:
            missing.append(str(key))
            continue
        for k in keys:
            bv, av = bref.get(k), arec.get(k)
            if bv is None or av is None:
                continue
            try:
                delta = abs(float(av) - float(bv))
                allowed = max(tolerance, abs(float(bv)) * relative_tolerance)
                if delta > allowed:
                    mismatches.append(
                        {
                            "key": key,
                            "attr": k,
                            "baseline": bv,
                            "actual": av,
                            "delta": float(av) - float(bv),
                            "allowed_delta": allowed,
                        }
                    )
            except (TypeError, ValueError):
                if av != bv:
                    mismatches.append(
                        {"key": key, "attr": k, "baseline": bv, "actual": av}
                    )

    unexpected = [str(key) for key in a_idx.keys() - b_idx.keys()]
    return {
        "ok": not mismatches and not missing and not duplicate_keys,
        "n_compared": len(b_idx),
        "n_mismatches": len(mismatches),
        "n_missing": len(missing),
        "n_unexpected": len(unexpected),
        "n_duplicate_keys": len(duplicate_keys),
        "mismatches": mismatches[:50],
        "missing_sample": missing[:20],
        "unexpected_sample": unexpected[:20],
        "duplicate_keys": duplicate_keys[:20],
    }
