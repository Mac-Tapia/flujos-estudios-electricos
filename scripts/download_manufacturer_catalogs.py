from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from flujos.ingestion.manufacturer_catalog import download_official_catalogs  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Descargar catálogos oficiales permitidos")
    parser.add_argument(
        "--output-dir", type=Path, default=ROOT / "data" / "reference" / "manufacturer_catalogs"
    )
    args = parser.parse_args()
    print(json.dumps(download_official_catalogs(args.output_dir), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
