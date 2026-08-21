"""Crea el paquete de revisión o adjunta una decisión profesional firmada."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from flujos.pide.review import create_review_package, record_professional_review  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Revisión y firma profesional del expediente PIDE")
    sub = parser.add_subparsers(dest="command", required=True)
    package = sub.add_parser("package")
    package.add_argument("files", nargs="+", type=Path)
    package.add_argument("--output", type=Path, required=True)
    sign = sub.add_parser("sign")
    sign.add_argument("manifest", type=Path)
    sign.add_argument("--reviewer", required=True)
    sign.add_argument("--license", required=True)
    sign.add_argument("--specialty", required=True)
    sign.add_argument("--organization", required=True)
    sign.add_argument(
        "--decision", choices=("approved", "approved_with_observations", "rejected"), required=True
    )
    sign.add_argument("--observations", default="")
    sign.add_argument("--signature-file", type=Path, required=True)
    sign.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "package":
        result = create_review_package(args.files, args.output)
    else:
        result = record_professional_review(
            args.manifest,
            reviewer_name=args.reviewer,
            professional_license=args.license,
            specialty=args.specialty,
            organization=args.organization,
            decision=args.decision,
            observations=args.observations,
            signature_file=args.signature_file,
            output_path=args.output,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return (
        0
        if result.get("status") in {"ready_for_review", "signed_external_evidence_attached"}
        else 2
    )


if __name__ == "__main__":
    raise SystemExit(main())
