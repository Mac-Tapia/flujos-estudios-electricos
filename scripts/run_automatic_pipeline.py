"""CLI única para ejecutar todo el proyecto abierto."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos.automatic_pipeline import run_automatic_pipeline  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Descubrir entradas, consolidar, simular y validar automáticamente"
    )
    parser.add_argument("--input-dir", default="data/raw")
    parser.add_argument("--system-id")
    parser.add_argument("--revision")
    parser.add_argument("--unified-output", default="data/processed/unified_model.json")
    parser.add_argument("--output", default="outputs/json/open_study_result.json")
    parser.add_argument("--gridlabd", default="gridlabd")
    args = parser.parse_args()
    try:
        summary = run_automatic_pipeline(
            input_directory=args.input_dir,
            unified_output=args.unified_output,
            result_output=args.output,
            system_id=args.system_id,
            revision=args.revision,
            gridlabd_executable=args.gridlabd,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["ok"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
