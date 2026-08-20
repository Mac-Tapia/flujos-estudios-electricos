"""Captura y entrena el surrogate GNN sobre ``MV Distribution Network``.

El script no materializa obras ni cambia parámetros de red. Ejecuta ComLdf en
Study Cases existentes y restaura el caso activo. PowerFactory debe estar libre
para que GetApplicationExt pueda abrir la base del usuario.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.bridge import PowerFactoryBridge, PowerFactoryError  # noqa: E402
from flujos.decision_layer.gnn import (  # noqa: E402
    DatasetGateError,
    SurrogateTrainingConfig,
    capture_powerfactory_surrogate_dataset,
    train_surrogate,
)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def _select_scenarios(bridge: PowerFactoryBridge, pattern: str | None, limit: int | None):
    scenarios = [scenario for scenario in bridge.list_scenarios() if scenario.kind == "StudyCase"]
    if pattern:
        needle = pattern.casefold()
        scenarios = [
            scenario
            for scenario in scenarios
            if needle in scenario.key.casefold() or needle in scenario.full_name.casefold()
        ]
    if limit is not None:
        scenarios = scenarios[: max(0, limit)]
    if not scenarios:
        raise PowerFactoryError("No hay Study Cases que coincidan con los filtros")
    return scenarios


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Capturar muestras ComLdf y entrenar surrogate de grafos"
    )
    parser.add_argument("--project", default="MV Distribution Network")
    parser.add_argument("--user", default="Lenovo Legion")
    parser.add_argument("--scenario-filter", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--show-gui", action="store_true")
    parser.add_argument("--system-base-mva", type=float, default=None)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=None,
        help="Entrenar un dataset ya capturado sin abrir PowerFactory",
    )
    parser.add_argument(
        "--dataset-output",
        type=Path,
        default=config.DATA_DIR / "reference" / "mv_distribution_network_gnn_dataset.json",
    )
    parser.add_argument(
        "--model-output",
        type=Path,
        default=config.JSON_DIR / "mv_distribution_network_gnn_surrogate.json",
    )
    parser.add_argument("--capture-only", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--test-fraction", type=float, default=0.25)
    parser.add_argument("--min-samples", type=int, default=20)
    parser.add_argument("--min-scenarios", type=int, default=3)
    parser.add_argument("--min-train-samples", type=int, default=10)
    parser.add_argument("--min-test-samples", type=int, default=4)
    parser.add_argument("--ridge-alpha", type=float, default=1e-6)
    parser.add_argument("--message-passing-steps", type=int, default=2)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    dataset: dict[str, Any]
    if args.dataset is not None:
        dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    else:
        os.environ["POWERFACTORY_PROJECT_NAME"] = args.project
        os.environ["POWERFACTORY_USER"] = args.user
        config.load_config()
        bridge = PowerFactoryBridge(
            show_gui=args.show_gui,
            allow_command_creation=False,
        )
        try:
            bridge.connect()
            bridge.activate_project(args.project)
            scenarios = _select_scenarios(bridge, args.scenario_filter, args.limit)
            dataset = capture_powerfactory_surrogate_dataset(
                bridge,
                scenarios,
                project_name=args.project,
                system_base_mva=args.system_base_mva,
            )
            _write_json(args.dataset_output, dataset)
            print(f"Dataset: {args.dataset_output.resolve()}")
        except (PowerFactoryError, RuntimeError) as exc:
            print(f"ERROR PowerFactory: {exc}", file=sys.stderr)
            return 1
        finally:
            bridge.disconnect()

    if args.capture_only:
        return 0 if dataset.get("status") == "complete" else 2

    training_config = SurrogateTrainingConfig(
        seed=args.seed,
        test_fraction=args.test_fraction,
        min_samples=args.min_samples,
        min_groups=args.min_scenarios,
        min_train_samples=args.min_train_samples,
        min_test_samples=args.min_test_samples,
        ridge_alpha=args.ridge_alpha,
        message_passing_steps=args.message_passing_steps,
        require_actual_source=True,
    )
    try:
        model = train_surrogate(dataset, training_config)
    except DatasetGateError as exc:
        print(json.dumps(exc.report, indent=2, default=str), file=sys.stderr)
        return 2
    _write_json(args.model_output, model)
    print(f"Modelo: {args.model_output.resolve()}")
    print(json.dumps(model["metrics"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
