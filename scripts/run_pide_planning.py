"""Ejecuta el estudio de largo plazo y prepara la cartera PIDE."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from flujos.pide.io import export_plan, load_study_input  # noqa: E402
from flujos.pide.planner import build_pide_plan  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Planeamiento de distribución 20 años y PIDE 4 años"
    )
    parser.add_argument("input", type=Path, help="Entrada JSON según docs/pide_module.md")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs" / "pide")
    args = parser.parse_args()
    plan = build_pide_plan(load_study_input(args.input))
    artifacts = export_plan(plan, args.output_dir)
    print(
        json.dumps(
            {
                "status": plan["status"],
                "pide_evidence_complete": plan["pide_evidence_complete"],
                "section_status": plan["section_status"],
                "missing_deliverables": plan["deliverables"]["missing"],
                "artifacts": artifacts,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if plan["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
