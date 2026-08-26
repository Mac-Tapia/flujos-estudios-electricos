"""Construcción del expediente técnico PIDE en JSON verificable."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from flujos.decision_layer.pide_evidence import build_pide_evidence


def write_pide_evidence_report(project: Mapping[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"project": dict(project), "evidence": build_pide_evidence(project)}
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return target
