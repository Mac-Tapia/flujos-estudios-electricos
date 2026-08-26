"""Revisión profesional y adjunto de firma externa sin suplantar identidad."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from flujos.contracts import file_sha256


def create_review_package(files: Iterable[str | Path], path: str | Path) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    missing: list[str] = []
    for raw in files:
        file = Path(raw)
        if not file.is_file():
            missing.append(str(file))
            continue
        records.append(
            {"path": str(file.resolve()), "size": file.stat().st_size, "sha256": file_sha256(file)}
        )
    manifest = {
        "status": "ready_for_review" if records and not missing else "incomplete",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "files": records,
        "missing_files": missing,
        "review_required": True,
        "signed": False,
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**manifest, "manifest_path": str(target), "manifest_sha256": file_sha256(target)}


def record_professional_review(
    manifest_path: str | Path,
    *,
    reviewer_name: str,
    professional_license: str,
    specialty: str,
    organization: str,
    decision: str,
    observations: str,
    signature_file: str | Path,
    output_path: str | Path,
) -> dict[str, Any]:
    allowed = {"approved", "approved_with_observations", "rejected"}
    if decision not in allowed:
        raise ValueError(f"decision debe pertenecer a {sorted(allowed)}")
    for field, value in {
        "reviewer_name": reviewer_name,
        "professional_license": professional_license,
        "specialty": specialty,
        "organization": organization,
    }.items():
        if not value.strip():
            raise ValueError(f"{field} es obligatorio")
    manifest_file = Path(manifest_path)
    signature = Path(signature_file)
    if not manifest_file.is_file() or not signature.is_file():
        raise ValueError("El manifiesto y el archivo de firma deben existir")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    current_mismatches = [
        row["path"]
        for row in manifest.get("files") or []
        if file_sha256(Path(row["path"])) != row.get("sha256")
    ]
    if current_mismatches:
        raise ValueError(
            f"El expediente cambió después de crear el manifiesto: {current_mismatches}"
        )
    review = {
        "status": "signed_external_evidence_attached",
        "decision": decision,
        "reviewer": {
            "name": reviewer_name,
            "professional_license": professional_license,
            "specialty": specialty,
            "organization": organization,
        },
        "observations": observations,
        "reviewed_at_utc": datetime.now(timezone.utc).isoformat(),
        "manifest_path": str(manifest_file.resolve()),
        "manifest_sha256": file_sha256(manifest_file),
        "signature_file": str(signature.resolve()),
        "signature_sha256": file_sha256(signature),
        "signature_identity_cryptographically_verified": False,
        "verification_note": "La identidad y vigencia profesional deben verificarse externamente; el sistema solo preserva hashes.",
    }
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**review, "review_path": str(target), "review_sha256": file_sha256(target)}
