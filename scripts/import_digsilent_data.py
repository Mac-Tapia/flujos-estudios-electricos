"""
Importar datos CSV/Excel de confiabilidad y demanda hacia DigSILENT PowerFactory.

Ejemplos:
  python scripts/import_digsilent_data.py --dry-run \\
    --reliability-assets templates/digsilent_data/reliability_assets.csv \\
    --reliability-loads templates/digsilent_data/reliability_load_points.csv \\
    --demand templates/digsilent_data/demand_loads.csv \\
    --filter DIAGNOSTICO

  python scripts/import_digsilent_data.py \\
    --reliability-assets path/to/real_assets.csv \\
    --demand path/to/real_loads.csv
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.bridge import PowerFactoryBridge, PowerFactoryError  # noqa: E402
from flujos.bridge.data_import import run_import, save_report  # noqa: E402
from flujos.utils.logging_config import setup_logging  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Cargar datos faltantes (confiabilidad / demanda) en DigSILENT "
            "vía PowerFactoryBridge. Use --dry-run antes de escribir."
        )
    )
    parser.add_argument(
        "--reliability-assets",
        type=str,
        default=None,
        help="CSV/Excel: failure_rate, MTTR por ElmLne/ElmTr*",
    )
    parser.add_argument(
        "--reliability-loads",
        type=str,
        default=None,
        help="CSV/Excel: load points (customers/weight/priority) en ElmLod",
    )
    parser.add_argument(
        "--demand",
        type=str,
        default=None,
        help="CSV/Excel: P/Q/scale de ElmLod",
    )
    parser.add_argument(
        "--demand-growth",
        type=str,
        default=None,
        help="CSV/Excel opcional: factor de crecimiento por año (scale masivo)",
    )
    parser.add_argument(
        "--connection-requests",
        type=str,
        default=None,
        help="CSV/Excel: nueva carga (name,p_mw,load_factor,bus,year)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Valida columnas y resuelve objetos sin escribir atributos",
    )
    parser.add_argument(
        "--filter",
        type=str,
        default=None,
        help="Substring del Study Case a activar (ej. DIAGNOSTICO)",
    )
    parser.add_argument(
        "--scenario-index",
        type=int,
        default=0,
        help="Índice del escenario filtrado (default 0)",
    )
    parser.add_argument(
        "--year",
        type=str,
        default=None,
        help="Filtro opcional de columna year en demand / demand_growth",
    )
    parser.add_argument("--show-gui", action="store_true")
    parser.add_argument(
        "--report",
        type=str,
        default=None,
        help="Ruta JSON del informe (default: outputs/json/import_digsilent_report.json)",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="Solo preflight (sin conectar ni importar)",
    )
    args = parser.parse_args()

    config.load_config()
    config.ensure_output_dirs()
    logger = setup_logging(config.LOG_DIR)

    if not any(
        [
            args.reliability_assets,
            args.reliability_loads,
            args.demand,
            args.demand_growth,
            args.connection_requests,
            args.preflight_only,
        ]
    ):
        parser.error(
            "Indique al menos un archivo (--reliability-assets, "
            "--reliability-loads, --demand, --demand-growth, "
            "--connection-requests) o --preflight-only"
        )

    bridge = PowerFactoryBridge(show_gui=args.show_gui)
    pre = bridge.preflight()
    print("=== PREFLIGHT ===")
    for item in pre.get("checks") or []:
        status = "OK" if item.get("ok") else "FAIL"
        print(f"  [{status}] {item.get('name')}: {item.get('detail')}")
    if not pre.get("ok"):
        print("PREFLIGHT falló — no se importará.")
        return 2
    if args.preflight_only:
        return 0

    report_path = Path(args.report) if args.report else (
        config.JSON_DIR / "import_digsilent_report.json"
    )

    try:
        t0 = time.perf_counter()
        bridge.connect()
        print(f"=== CONNECT OK ({round(time.perf_counter() - t0, 2)}s) ===")
        bridge.activate_project()
        print(f"=== PROJECT: {config.get_project_name()} ===")

        scenario_key = None
        active = bridge.app.GetActiveStudyCase()
        if active is not None:
            scenario_key = getattr(active, "loc_name", None)

        if args.filter:
            scenarios = [s for s in bridge.list_scenarios() if s.kind == "StudyCase"]
            scenarios = [
                s
                for s in scenarios
                if args.filter in s.full_name or args.filter in s.key
            ]
            if not scenarios:
                raise PowerFactoryError(
                    f"No hay StudyCase que coincida con filter={args.filter!r}"
                )
            if args.scenario_index < 0 or args.scenario_index >= len(scenarios):
                raise PowerFactoryError(
                    f"scenario-index {args.scenario_index} fuera de rango "
                    f"(0..{len(scenarios) - 1})"
                )
            sc = scenarios[args.scenario_index]
            bridge.activate_scenario(sc)
            scenario_key = sc.key
            print(f"=== SCENARIO: {sc.key} ===")
        elif scenario_key:
            print(f"=== SCENARIO (activo): {scenario_key} ===")

        mode = "DRY-RUN" if args.dry_run else "WRITE"
        print(f"=== IMPORT ({mode}) ===")
        report = run_import(
            bridge,
            reliability_assets=args.reliability_assets,
            reliability_loads=args.reliability_loads,
            demand=args.demand,
            demand_growth=args.demand_growth,
            connection_requests=args.connection_requests,
            dry_run=args.dry_run,
            year_filter=args.year,
            project_name=config.get_project_name(),
            scenario_name=scenario_key,
        )
        save_report(report, report_path)
        counts = report.to_dict()["counts"]
        print(
            f"written={counts['written']} not_found={counts['not_found']} "
            f"failed={counts['failed']} skipped={counts['skipped']} "
            f"warnings={counts['warnings']}"
        )
        print(f"Informe: {report_path}")
        if report.warnings:
            print("--- warnings (máx 15) ---")
            for w in report.warnings[:15]:
                print(f"  ! {w}")

        # Código de salida: fallo duro si hay failed; not_found no es fatal en dry-run
        if counts["failed"]:
            return 1
        if not args.dry_run and counts["written"] == 0 and (
            args.reliability_assets
            or args.reliability_loads
            or args.demand
            or args.connection_requests
        ):
            logger.warning("Import real sin ningún 'written' — revise not_found/skipped")
            return 1
        return 0
    except PowerFactoryError as exc:
        logger.error("%s", exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except (FileNotFoundError, ValueError) as exc:
        logger.error("%s", exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        bridge.disconnect()


if __name__ == "__main__":
    sys.exit(main())
