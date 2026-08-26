"""Valida el paquete de datos reales PIDE antes de usar PowerFactory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from flujos.pide.real_data import (  # noqa: E402
    load_and_validate_real_data,
    write_csv_templates,
    write_validation_report,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validación de datos comerciales, técnicos, geográficos y económicos PIDE"
    )
    parser.add_argument("data_dir", type=Path, nargs="?")
    parser.add_argument("--create-templates", type=Path)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "outputs" / "pide" / "data_validation.json"
    )
    args = parser.parse_args()
    if args.create_templates:
        paths = write_csv_templates(args.create_templates)
        print(
            json.dumps(
                {"status": "created", "files": [str(path) for path in paths]},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.data_dir is None:
        parser.error("indique data_dir o --create-templates")
    result = load_and_validate_real_data(args.data_dir)
    write_validation_report(result, args.report)
    print(
        json.dumps(
            {"status": result["status"], "errors": result["errors"], "report": str(args.report)},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
