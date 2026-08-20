#!/usr/bin/env python
"""
Evaluación de nueva carga en alimentador (PIDE).

Flujo:
  1) Lee Excel/CSV (potencia, factor de carga, nodo, año)
  2) Carga/crea ElmLod en DigSILENT
  3) Corre estudios en StudyCases (opcionalmente filtrados por años)
  4) Diagnostica viabilidad, problemas por año, obras y naturaleza PIDE
     (refuerzo / ampliación / mejoramiento)

Ejemplos:
  python scripts/run_connection_assessment.py --dry-run \\
    --requests templates/digsilent_data/connection_requests.csv

  python scripts/run_connection_assessment.py \\
    --requests path/to/solicitudes.xlsx --filter DIAGNOSTICO --limit 6
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.bridge import PowerFactoryBridge, PowerFactoryError  # noqa: E402
from flujos.bridge.data_import import (  # noqa: E402
    ImportReport,
    import_connection_requests,
    save_report,
)
from flujos.export import export_all  # noqa: E402
from flujos.studies.connection_assessment import diagnose_connection  # noqa: E402
from flujos.utils.logging_config import setup_logging  # noqa: E402


def _export_assessment_excel(assessment: dict, path: Path) -> Path:
    import pandas as pd

    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for a in assessment.get("assessments") or []:
        req = a.get("request") or {}
        pide = a.get("pide") or {}
        impl = a.get("implementation") or {}
        rows.append(
            {
                "solicitud": req.get("name"),
                "bus": req.get("bus"),
                "p_mw": req.get("p_mw"),
                "load_factor": req.get("load_factor"),
                "p_effective_mw": req.get("p_effective_mw"),
                "year_conexion": a.get("connection_year"),
                "veredicto": a.get("verdict"),
                "nota": a.get("verdict_note"),
                "anios_problema": ",".join(a.get("problem_years") or []),
                "anio_implementar": impl.get("implement_year"),
                "pide": pide.get("pide_label") or pide.get("pide_category"),
                "pide_rationale": pide.get("rationale"),
                "n_obras": a.get("n_required_works"),
            }
        )
    works = []
    for a in assessment.get("assessments") or []:
        for w in a.get("required_works") or []:
            works.append(
                {
                    "solicitud": (a.get("request") or {}).get("name"),
                    "element": w.get("element"),
                    "action": w.get("action"),
                    "pide": w.get("pide_label") or w.get("pide_category"),
                    "loading_pct": w.get("loading_pct"),
                    "implement_year": w.get("implement_year"),
                    "first_problem_year": w.get("first_problem_year"),
                    "scenarios": ",".join(w.get("scenarios") or []),
                    "rationale": w.get("rationale"),
                }
            )

    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        pd.DataFrame(rows).to_excel(xw, sheet_name="diagnostico", index=False)
        pd.DataFrame(works).to_excel(xw, sheet_name="obras_pide", index=False)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Nueva carga -> DigSILENT -> estudios -> diagnóstico PIDE"
    )
    parser.add_argument(
        "--requests",
        type=str,
        required=True,
        help="CSV/Excel: name,p_mw,load_factor,bus,year",
    )
    parser.add_argument("--dry-run", action="store_true", help="No escribe en PF")
    parser.add_argument(
        "--skip-studies",
        action="store_true",
        help="Solo importa; no corre estudios (usa --input-json)",
    )
    parser.add_argument(
        "--input-json",
        type=str,
        default=None,
        help="JSON de estudios ya corrido (salta ejecución PF de estudios)",
    )
    parser.add_argument("--filter", type=str, default=None, help="Filtro StudyCase")
    parser.add_argument("--limit", type=int, default=None, help="Límite de StudyCases")
    parser.add_argument(
        "--studies",
        nargs="*",
        default=None,
        help="Subconjunto de estudios (default: STUDY_TYPES)",
    )
    parser.add_argument("--show-gui", action="store_true")
    parser.add_argument(
        "--lead-time",
        type=int,
        default=0,
        help="Años de anticipación para implementar obras",
    )
    args = parser.parse_args()

    config.load_config()
    config.ensure_output_dirs()
    logger = setup_logging(config.LOG_DIR)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    bridge = PowerFactoryBridge(show_gui=args.show_gui)
    requests: list[dict] = []
    results: dict | None = None

    try:
        pre = bridge.preflight()
        if not pre.get("ok"):
            for c in pre["checks"]:
                if not c["ok"]:
                    print(f"PREFLIGHT FAIL [{c['name']}]: {c['detail']}", file=sys.stderr)
            return 2

        bridge.connect()
        bridge.activate_project()

        # Activar primer StudyCase filtrado si aplica
        scenarios = [s for s in bridge.list_scenarios() if s.kind == "StudyCase"]
        if args.filter:
            scenarios = [
                s
                for s in scenarios
                if args.filter in s.full_name or args.filter in s.key
            ]
        if scenarios:
            bridge.activate_scenario(scenarios[0])

        report = ImportReport(
            dry_run=args.dry_run,
            project=config.get_project_name(),
            scenario=scenarios[0].key if scenarios else None,
        )
        requests = import_connection_requests(
            bridge,
            args.requests,
            dry_run=args.dry_run,
            report=report,
        )
        imp_path = save_report(
            report, config.JSON_DIR / f"connection_import_{stamp}.json"
        )
        logger.info("Import report: %s", imp_path)
        print(f"Solicitudes procesadas: {len(requests)}")
        print(f"Import JSON: {imp_path}")

        if args.dry_run:
            print("DRY-RUN: no se corren estudios (use sin --dry-run).")
            # Aún así se puede diagnosticar si hay JSON previo
            if not args.input_json:
                return 0

        if args.input_json:
            results = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        elif not args.skip_studies:
            if args.limit is not None:
                scenarios = scenarios[: max(0, args.limit)]
            if not scenarios:
                print("ERROR: ningún StudyCase tras filtros.", file=sys.stderr)
                return 1
            study_types = tuple(args.studies) if args.studies else config.STUDY_TYPES
            logger.info("Corriendo %d estudios × %d escenarios", len(study_types), len(scenarios))
            results = bridge.run_all_studies_all_scenarios(
                study_types=study_types,
                scenarios=scenarios,
            )
            paths = export_all(results)
            logger.info("Estudios exportados: %s", paths.get("json"))
            print(f"Estudios JSON: {paths.get('json')}")
        else:
            print("ERROR: --skip-studies requiere --input-json", file=sys.stderr)
            return 1

        assessment = diagnose_connection(
            results,
            requests,
            lead_time_years=args.lead_time,
        )
        out_json = config.JSON_DIR / f"connection_assessment_{stamp}.json"
        out_json.write_text(
            json.dumps(assessment, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        out_xlsx = config.EXCEL_DIR / f"connection_assessment_{stamp}.xlsx"
        _export_assessment_excel(assessment, out_xlsx)

        summary = assessment.get("summary") or {}
        print("--- Diagnóstico conexión / PIDE ---")
        print(
            f"viable={summary.get('n_viable')} "
            f"con_obras={summary.get('n_viable_con_obras')} "
            f"no_viable={summary.get('n_no_viable')}"
        )
        for a in assessment.get("assessments") or []:
            req = a.get("request") or {}
            pide = a.get("pide") or {}
            impl = a.get("implementation") or {}
            print(
                f"  • {req.get('name')}: {a.get('verdict')} | "
                f"PIDE={pide.get('pide_label')} | "
                f"implementar={impl.get('implement_year')} | "
                f"problemas={a.get('problem_years')}"
            )
        print(f"JSON: {out_json}")
        print(f"Excel: {out_xlsx}")
        return 0

    except PowerFactoryError as exc:
        logger.error("%s", exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        logger.exception("Fallo en connection assessment")
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        bridge.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
