"""Captura un baseline reproducible desde un proyecto PowerFactory real.

Solo ejecuta estudios de lectura/cálculo. No importa datos ni materializa obras.
El Study Case activo se restaura incluso si un estudio falla.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.bridge import PowerFactoryBridge, PowerFactoryError  # noqa: E402
from flujos.contracts import file_sha256, runtime_metadata  # noqa: E402

SAFE_STUDIES = ("load_flow", "short_circuit", "demand")


def _select_scenario(bridge: PowerFactoryBridge, pattern: str | None):
    scenarios = [s for s in bridge.list_scenarios() if s.kind == "StudyCase"]
    if pattern:
        matches = [s for s in scenarios if pattern.lower() in s.key.lower()]
        if matches:
            return matches[0]
    if not scenarios:
        raise PowerFactoryError("El proyecto no contiene Study Cases")
    return next((s for s in scenarios if "base" in s.key.lower()), scenarios[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Capturar baseline PowerFactory")
    parser.add_argument("--project", default="MV Distribution Network")
    parser.add_argument("--scenario", default=None, help="Substring del Study Case")
    parser.add_argument("--studies", nargs="+", choices=SAFE_STUDIES, default=list(SAFE_STUDIES))
    parser.add_argument(
        "--output",
        type=Path,
        default=config.DATA_DIR / "reference" / "mv_distribution_network_golden.json",
    )
    args = parser.parse_args(argv)

    bridge = PowerFactoryBridge(show_gui=False, allow_command_creation=False)
    try:
        preflight = bridge.preflight()
        if not preflight["ok"]:
            raise PowerFactoryError("Preflight PowerFactory falló")
        bridge.connect()
        project = bridge.activate_project(args.project)
        scenario = _select_scenario(bridge, args.scenario)
        bridge.remember_original_case()
        bridge.activate_scenario(scenario)
        with bridge.preserve_operational_state(strict=True) as state_guard:
            results = {study: bridge.run_study(study) for study in args.studies}
        state_restoration = state_guard.report.to_dict()
        if not state_restoration["ok"]:
            raise PowerFactoryError(
                "La captura se canceló porque el estado operativo no pudo "
                "restaurarse por completo"
            )
        payload = {
            "schema_version": 1,
            "reference_status": "captured_unreviewed",
            "project": getattr(project, "loc_name", args.project),
            "scenario": scenario.key,
            "metadata": {
                **runtime_metadata(),
                "powerfactory_installation": bridge.install_path,
                "powerfactory_user": config.get_powerfactory_user(),
                "settings_sha256": file_sha256(config.CONFIG_DIR / "settings.yaml"),
                "norms_sha256": file_sha256(config.CONFIG_DIR / "norms.yaml"),
            },
            "state_restoration": state_restoration,
            "scenarios": {scenario.key: results},
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        print(args.output.resolve())
        return 0 if all(r.get("status") != "failed" for r in results.values()) else 2
    except (PowerFactoryError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        bridge.restore_original_case()
        bridge.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
