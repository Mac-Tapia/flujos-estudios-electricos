"""
Ejecuta los estudios configurados en todos los años/escenarios del proyecto
y exporta Excel/CSV/JSON consolidados.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.bridge import PowerFactoryBridge, PowerFactoryError  # noqa: E402
from flujos.export import export_all  # noqa: E402
from flujos.utils.logging_config import setup_logging  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Correr estudios PowerFactory")
    parser.add_argument("--show-gui", action="store_true", help="Mostrar GUI de PF")
    parser.add_argument(
        "--allow-command-creation",
        action="store_true",
        help="Permitir crear comandos faltantes en el Study Case (opt-in)",
    )
    parser.add_argument(
        "--studies",
        nargs="*",
        default=None,
        help="Subconjunto de estudios (default: los seis)",
    )
    parser.add_argument(
        "--excel-layout",
        choices=("by_study", "by_scenario", "flat"),
        default="by_study",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limitar número de study cases (pruebas). Sin flag = todos.",
    )
    parser.add_argument(
        "--filter",
        type=str,
        default=None,
        help="Substring del path del escenario (ej. DIAGNOSTICO o 'SER Alt.1').",
    )
    args = parser.parse_args()

    config.load_config()
    config.ensure_output_dirs()
    logger = setup_logging(config.LOG_DIR)
    logger.info("Proyecto: %s", config.get_project_name())

    bridge = PowerFactoryBridge(
        show_gui=args.show_gui,
        allow_command_creation=args.allow_command_creation,
    )
    try:
        pre = bridge.preflight()
        if not pre.get("ok"):
            for c in pre["checks"]:
                if not c["ok"]:
                    print(f"PREFLIGHT FAIL [{c['name']}]: {c['detail']}", file=sys.stderr)
            return 2
        bridge.connect()
        bridge.activate_project()
        inv = bridge.network_inventory()
        logger.info(
            "Inventario red: buses=%s lines=%s trafos=%s gens=%s loads=%s relays=%s",
            inv["buses"],
            inv["lines"],
            inv["transformers"],
            inv["generators"],
            inv["loads"],
            inv["relays"],
        )
        scenarios = [s for s in bridge.list_scenarios() if s.kind == "StudyCase"]
        if args.filter:
            scenarios = [s for s in scenarios if args.filter in s.full_name or args.filter in s.key]
        if args.limit is not None:
            scenarios = scenarios[: max(0, args.limit)]
        logger.info("Escenarios a ejecutar: %d", len(scenarios))
        for sc in scenarios:
            logger.info("  - %s", sc.key)
        if not scenarios:
            print(
                "ERROR: ningún StudyCase tras filtros. "
                "Revise --filter/--limit o el proyecto activo.",
                file=sys.stderr,
            )
            return 1

        study_types = tuple(args.studies) if args.studies else config.STUDY_TYPES
        results = bridge.run_all_studies_all_scenarios(
            study_types=study_types,
            scenarios=scenarios,
        )
        paths = export_all(results, excel_layout=args.excel_layout)
        logger.info("Excel: %s", paths["excel"])
        logger.info("CSV:   %s", paths["csv"])
        logger.info("JSON:  %s", paths["json"])
        print("Exportaciones:")
        for k, p in paths.items():
            print(f"  {k}: {p}")
        return 0
    except PowerFactoryError as exc:
        logger.error("%s", exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        logger.error("%s", exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        bridge.disconnect()


if __name__ == "__main__":
    sys.exit(main())
