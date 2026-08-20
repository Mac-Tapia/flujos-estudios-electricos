#!/usr/bin/env python
"""Ejecuta transferencia de carga con restauración del estado PowerFactory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.bridge import PowerFactoryBridge, PowerFactoryError  # noqa: E402
from flujos.contracts import StudyStatus  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Estudio seguro de transferencia de carga")
    parser.add_argument("--project", default="MV Distribution Network")
    parser.add_argument("--show-gui", action="store_true")
    parser.add_argument(
        "--allow-command-creation",
        action="store_true",
        help="Permitir crear comandos faltantes en el Study Case (opt-in)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=config.JSON_DIR / "load_transfer_last.json",
    )
    args = parser.parse_args(argv)

    config.ensure_output_dirs()
    bridge = PowerFactoryBridge(
        show_gui=args.show_gui,
        allow_command_creation=args.allow_command_creation,
    )
    try:
        bridge.connect()
        bridge.activate_project(args.project)
        with bridge.preserve_operational_state(strict=True) as state_guard:
            result = bridge.run_study("load_transfer")
        restoration = state_guard.report.to_dict()
        if not restoration["ok"]:
            raise PowerFactoryError("No se pudo restaurar por completo el estado operativo")
        result["state_restoration"] = restoration
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        summary = result.get("summary") or {}
        print(
            f"status={result.get('status')} ties={summary.get('n_ties')} "
            f"feeders={summary.get('n_feeders')}"
        )
        print(f"best={summary.get('best_transfer')}")
        print(f"max_feasible_mw={summary.get('max_feasible_transfer_mw')}")
        print(f"json={args.output.resolve()}")
        return 0 if result.get("status") == StudyStatus.SUCCESS.value else 2
    except (PowerFactoryError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        bridge.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
