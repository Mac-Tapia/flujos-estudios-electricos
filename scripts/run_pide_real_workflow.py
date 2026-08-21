"""Flujo auditable: datos reales -> PowerFactory -> PIDE -> expediente de revisión."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from flujos.bridge.powerfactory_bridge import connect  # noqa: E402
from flujos.pide.io import export_plan  # noqa: E402
from flujos.pide.planner import build_pide_plan  # noqa: E402
from flujos.pide.powerfactory import execute_pide_powerfactory  # noqa: E402
from flujos.pide.real_conversion import build_study_input_from_real_data  # noqa: E402
from flujos.pide.real_data import load_and_validate_real_data, write_validation_report  # noqa: E402
from flujos.pide.review import create_review_package  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs" / "pide_real")
    parser.add_argument("--show-gui", action="store_true")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    validated = load_and_validate_real_data(args.data_dir)
    validation_path = args.output_dir / "data_validation.json"
    write_validation_report(validated, validation_path)
    if not validated["complete"]:
        print(
            json.dumps(
                {"status": "blocked", "stage": "data", "errors": validated["errors"]},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    bridge = connect(show_gui=args.show_gui)
    bridge.activate_project()
    pf = execute_pide_powerfactory(
        bridge,
        scenario_rows=validated["data"]["scenarios"],
        input_checksums=validated["checksums"],
        output_path=args.output_dir / "powerfactory_results.json",
    )
    if not pf["complete"]:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "stage": "powerfactory",
                    "errors": pf.get("errors") or pf.get("failed_or_partial_studies"),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 3
    study_input = build_study_input_from_real_data(
        validated, data_dir=args.data_dir, powerfactory_result=pf
    )
    plan = build_pide_plan(study_input)
    deliverables = export_plan(plan, args.output_dir / "deliverables")
    evidence = [
        validation_path,
        Path(pf["result_file"]),
        *(Path(path) for path in deliverables.values()),
    ]
    review = create_review_package(evidence, args.output_dir / "review_manifest.json")
    summary = {
        "status": "ready_for_professional_review",
        "plan_status": plan["status"],
        "deliverables": deliverables,
        "review_manifest": review["manifest_file"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if plan["status"] == "complete" else 4


if __name__ == "__main__":
    raise SystemExit(main())
