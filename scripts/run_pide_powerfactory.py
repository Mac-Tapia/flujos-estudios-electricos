"""Valida datos y ejecuta los Study Cases PIDE declarados."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from flujos.bridge.powerfactory_bridge import connect  # noqa: E402
from flujos.pide.powerfactory import execute_pide_powerfactory  # noqa: E402
from flujos.pide.real_data import load_and_validate_real_data  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Ejecución PowerFactory para el expediente PIDE")
    parser.add_argument("data_dir", type=Path)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "outputs" / "pide" / "powerfactory_results.json"
    )
    parser.add_argument("--show-gui", action="store_true")
    args = parser.parse_args()
    validated = load_and_validate_real_data(args.data_dir)
    if not validated["complete"]:
        print(
            json.dumps(
                {"status": "blocked", "errors": validated["errors"]}, ensure_ascii=False, indent=2
            )
        )
        return 2
    bridge = connect(show_gui=args.show_gui)
    bridge.activate_project()
    result = execute_pide_powerfactory(
        bridge,
        scenario_rows=validated["data"]["scenarios"],
        input_checksums=validated["checksums"],
        output_path=args.output,
    )
    print(
        json.dumps(
            {key: value for key, value in result.items() if key != "results"},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result.get("complete") else 3


if __name__ == "__main__":
    raise SystemExit(main())
