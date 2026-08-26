from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from flujos.config import study_section  # noqa: E402
from flujos.ingestion.consolidator import _read_dgs_ascii  # noqa: E402
from flujos.ingestion.dgs_type_resolver import (  # noqa: E402
    complete_empty_dgs_line_types,
    resolve_dgs_line_types,
)
from flujos.ingestion.manufacturer_catalog import load_catalog_csv  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resolver tipos DGS contra bibliotecas y catálogos oficiales"
    )
    parser.add_argument("dgs", type=Path)
    parser.add_argument("--library-dgs", action="append", type=Path, default=[])
    parser.add_argument("--manufacturer-catalog", type=Path)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "outputs" / "dgs_type_resolution.json"
    )
    args = parser.parse_args()
    tables = _read_dgs_ascii(args.dgs)
    completion = None
    settings = study_section("dgs_import")
    if settings.get("complete_empty_type_only", True):
        completion = complete_empty_dgs_line_types(
            tables,
            defaults_by_voltage=settings.get("type_defaults_by_voltage") or {},
            unknown_voltage_default=settings.get("unknown_voltage_default"),
        )
    library_types = []
    for library in args.library_dgs:
        library_types.extend(_read_dgs_ascii(library).get("TypLne") or [])
    catalog = load_catalog_csv(args.manufacturer_catalog) if args.manufacturer_catalog else ()
    result = resolve_dgs_line_types(
        tables, external_type_library=library_types, manufacturer_catalog=catalog
    )
    result["empty_type_completion"] = completion
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(
        json.dumps(
            {"status": result["status"], **result["counts"], "output": str(args.output)},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result["status"] == "complete" else 3


if __name__ == "__main__":
    raise SystemExit(main())
