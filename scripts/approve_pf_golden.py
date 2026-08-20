"""Aprueba explícitamente una captura PowerFactory como referencia golden.

La aprobación no se infiere de una ejecución exitosa: exige identidad del
revisor, nota técnica y aceptación explícita. El archivo conserva el checksum
de la captura anterior a la aprobación.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.utils.validation import reference_readiness  # noqa: E402


def _study_statuses(payload: dict) -> list[str]:
    return [
        str(block.get("status") or "missing")
        for studies in (payload.get("scenarios") or {}).values()
        if isinstance(studies, dict)
        for block in studies.values()
        if isinstance(block, dict)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Aprobar referencia golden PowerFactory")
    parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        default=config.DATA_DIR / "reference" / "mv_distribution_network_golden.json",
    )
    parser.add_argument("--project", default="MV Distribution Network")
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--note", required=True)
    parser.add_argument("--accept-incomplete", action="store_true")
    parser.add_argument(
        "--approve",
        action="store_true",
        help="Sin este flag solo se realiza la validación previa (dry-run)",
    )
    args = parser.parse_args(argv)

    raw = args.path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    readiness = reference_readiness(payload, expected_project=args.project)
    if not readiness["structurally_valid"]:
        print(
            "ERROR: captura inválida: " + ", ".join(readiness["missing_or_invalid"]),
            file=sys.stderr,
        )
        return 2
    if len(args.note.strip()) < 10:
        print("ERROR: la nota técnica debe tener al menos 10 caracteres", file=sys.stderr)
        return 2

    statuses = _study_statuses(payload)
    incomplete = [s for s in statuses if s != "success"]
    if incomplete and not args.accept_incomplete:
        print(
            "ERROR: existen estudios no exitosos: " + ", ".join(sorted(set(incomplete))),
            file=sys.stderr,
        )
        print("Revise la captura o use --accept-incomplete con justificación.", file=sys.stderr)
        return 3

    if not args.approve:
        print("Validación previa OK; no se modificó el archivo. Añada --approve para aprobar.")
        return 0

    payload["reference_status"] = "approved"
    payload["technical_review"] = {
        "reviewer": args.reviewer.strip(),
        "reviewed_at_utc": datetime.now(timezone.utc).isoformat(),
        "note": args.note.strip(),
        "accepted_incomplete_results": bool(incomplete),
        "capture_sha256": hashlib.sha256(raw).hexdigest(),
    }
    args.path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(f"Referencia aprobada: {args.path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
