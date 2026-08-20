"""Compara exportaciones PowerFactory base/alternativa sin modificar el modelo."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.contracts import file_sha256, runtime_metadata  # noqa: E402
from flujos.decision_layer.reevaluation import reevaluate_results  # noqa: E402


def _load_json(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: se esperaba un objeto JSON")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Cierre técnico no aprobatorio de una reevaluación PowerFactory"
    )
    parser.add_argument("baseline", type=Path)
    parser.add_argument("alternative", type=Path)
    parser.add_argument(
        "--studies",
        nargs="+",
        default=list(config.STUDY_TYPES),
        help="Estudios obligatorios (por defecto, todos los configurados)",
    )
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=None,
        help="Escenarios obligatorios; por defecto se exige la unión de ambos JSON",
    )
    parser.add_argument("--absolute-tolerance", type=float, default=1e-6)
    parser.add_argument("--relative-tolerance", type=float, default=1e-4)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        baseline = _load_json(args.baseline)
        alternative = _load_json(args.alternative)
        result = reevaluate_results(
            baseline,
            alternative,
            required_studies=args.studies,
            required_scenarios=args.scenarios,
            absolute_tolerance=args.absolute_tolerance,
            relative_tolerance=args.relative_tolerance,
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    result["provenance"] = {
        **runtime_metadata(),
        "baseline_file": str(args.baseline.resolve()),
        "baseline_sha256": file_sha256(args.baseline),
        "alternative_file": str(args.alternative.resolve()),
        "alternative_sha256": file_sha256(args.alternative),
        "comparison_engine": "flujos.decision_layer.reevaluation",
        "mutates_powerfactory_model": False,
        "warning": (
            "Este cierre nunca constituye aprobación final; requiere revisión técnica humana."
        ),
    }
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    output = args.output or (config.JSON_DIR / f"reevaluation_{stamp}.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")

    print(f"Estado: {result['status']}")
    print(f"PowerFactory reevaluado: {result['powerfactory_reevaluated']}")
    print("Aprobación final automática: False")
    print(f"Salida: {output.resolve()}")

    return {
        "eligible_for_technical_review": 0,
        "incomplete": 2,
        "no_improvement": 3,
        "regression": 4,
    }[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
