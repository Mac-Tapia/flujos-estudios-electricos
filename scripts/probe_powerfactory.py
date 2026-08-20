"""
Probar conexión DigSILENT y ejecutar estudios uno a uno en un escenario.

Útil para diagnóstico: no orquesta a ciegas todos los escenarios.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.bridge import PowerFactoryBridge, PowerFactoryError  # noqa: E402
from flujos.contracts import StudyStatus, infer_status  # noqa: E402
from flujos.utils.logging_config import setup_logging  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Conectar DigSILENT y correr estudios uno a uno (diagnóstico)"
    )
    parser.add_argument("--show-gui", action="store_true")
    parser.add_argument(
        "--allow-command-creation",
        action="store_true",
        help="Permitir crear comandos faltantes en el Study Case (opt-in)",
    )
    parser.add_argument(
        "--filter",
        type=str,
        default="DIAGNOSTICO",
        help="Substring del escenario (default: DIAGNOSTICO)",
    )
    parser.add_argument(
        "--scenario-index",
        type=int,
        default=0,
        help="Índice del escenario filtrado (default: 0)",
    )
    parser.add_argument(
        "--studies",
        nargs="*",
        default=None,
        help="Estudios a correr (default: todos los configurados)",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="Solo checklist de prerequisitos (sin abrir PF)",
    )
    args = parser.parse_args()

    config.load_config()
    config.ensure_output_dirs()
    logger = setup_logging(config.LOG_DIR)

    bridge = PowerFactoryBridge(
        show_gui=args.show_gui,
        allow_command_creation=args.allow_command_creation,
    )
    report: dict = {
        "project": config.get_project_name(),
        "preflight": None,
        "connect": None,
        "activate_project": None,
        "scenario": None,
        "studies": {},
    }

    pre = bridge.preflight()
    report["preflight"] = pre
    print("=== PREFLIGHT ===")
    for item in pre.get("checks") or []:
        status = "OK" if item.get("ok") else "FAIL"
        print(f"  [{status}] {item.get('name')}: {item.get('detail')}")
    if not pre.get("ok"):
        print("\nPREFLIGHT falló — no se intentará conectar.")
        out = config.JSON_DIR / "probe_connection.json"
        out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"Informe: {out}")
        return 2

    if args.preflight_only:
        out = config.JSON_DIR / "probe_connection.json"
        out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"\nPreflight OK. Informe: {out}")
        return 0

    try:
        t0 = time.perf_counter()
        bridge.connect()
        report["connect"] = {
            "ok": True,
            "seconds": round(time.perf_counter() - t0, 2),
            "install": bridge.install_path,
        }
        print(f"\n=== CONNECT OK ({report['connect']['seconds']}s) ===")
        print(f"  install: {bridge.install_path}")

        t0 = time.perf_counter()
        prj = bridge.activate_project()
        report["activate_project"] = {
            "ok": True,
            "seconds": round(time.perf_counter() - t0, 2),
            "project": config.get_project_name(),
            "active": getattr(prj, "loc_name", None),
        }
        print(f"=== PROJECT ACTIVE ({report['activate_project']['seconds']}s) ===")

        inventory = bridge.network_inventory()
        report["network_inventory"] = inventory
        print(
            "  network:",
            ", ".join(f"{k}={v}" for k, v in inventory.items()),
        )

        scenarios = [s for s in bridge.list_scenarios() if s.kind == "StudyCase"]
        if args.filter:
            scenarios = [
                s
                for s in scenarios
                if args.filter in s.full_name or args.filter in s.key
            ]
        if not scenarios:
            raise PowerFactoryError(
                f"No hay StudyCase que coincida con filter='{args.filter}'."
            )
        if args.scenario_index < 0 or args.scenario_index >= len(scenarios):
            raise PowerFactoryError(
                f"scenario-index {args.scenario_index} fuera de rango "
                f"(0..{len(scenarios)-1})"
            )
        sc = scenarios[args.scenario_index]
        bridge.activate_scenario(sc)
        report["scenario"] = {"key": sc.key, "full_name": sc.full_name, "ok": True}
        print(f"=== SCENARIO: {sc.key} ===")

        study_types = tuple(args.studies) if args.studies else config.STUDY_TYPES
        for st in study_types:
            print(f"\n--- study: {st} ---")
            t0 = time.perf_counter()
            try:
                result = bridge.run_study(st)
                elapsed = round(time.perf_counter() - t0, 2)
                n_rec = len(result.get("records") or [])
                study_status = infer_status(result)
                ok = study_status is StudyStatus.SUCCESS
                message = str(result.get("message") or result.get("error") or "")
                n_violations = len(result.get("violations") or [])
                entry: dict[str, Any] = {
                    "ok": ok,
                    "status": study_status.value,
                    "seconds": elapsed,
                    "n_records": n_rec,
                    "message": message,
                    "summary": result.get("summary"),
                    "n_violations": n_violations,
                    "error": result.get("error"),
                    "data_quality": result.get("data_quality"),
                    "warnings": result.get("warnings") or [],
                }
                report["studies"][st] = entry
                status = study_status.value.upper()
                print(
                    f"  [{status}] {elapsed}s records={n_rec} "
                    f"violations={n_violations} msg={message[:120]}"
                )
            except Exception as exc:
                elapsed = round(time.perf_counter() - t0, 2)
                report["studies"][st] = {
                    "ok": False,
                    "seconds": elapsed,
                    "error": str(exc),
                    "n_records": 0,
                }
                print(f"  [FAIL] {elapsed}s ERROR: {exc}")
                logger.exception("Fallo en estudio %s", st)

        out = config.JSON_DIR / "probe_connection.json"
        out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"\nInforme: {out}")
        statuses = {v.get("status", "failed") for v in report["studies"].values()}
        if StudyStatus.FAILED.value in statuses:
            return 1
        if StudyStatus.PARTIAL.value in statuses:
            return 3
        return 0
    except PowerFactoryError as exc:
        logger.error("%s", exc)
        report["fatal"] = str(exc)
        out = config.JSON_DIR / "probe_connection.json"
        out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"ERROR: {exc}", file=sys.stderr)
        print(f"Informe parcial: {out}")
        return 1
    except RuntimeError as exc:
        logger.error("%s", exc)
        report["fatal"] = str(exc)
        out = config.JSON_DIR / "probe_connection.json"
        out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        bridge.disconnect()


if __name__ == "__main__":
    sys.exit(main())
