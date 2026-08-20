"""CLI de punta a punta para la arquitectura abierta."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos.open_pipeline import run_open_pipeline  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Ejecutar pandapower + GridLAB-D sin PowerFactory")
    parser.add_argument("--input", default="data/processed/unified_model.json")
    parser.add_argument("--output", default="outputs/json/open_study_result.json")
    parser.add_argument("--gridlabd", default="gridlabd", help="Ruta o nombre del ejecutable")
    args = parser.parse_args()
    try:
        result = run_open_pipeline(args.input, args.output, gridlabd_executable=args.gridlabd)
    except (ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"Resultado abierto: {Path(args.output).resolve()}")
    print(
        f"Validación cruzada={result['cross_validation']['status']} producción={result['production_ready']}"
    )
    return 0 if result["production_ready"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
