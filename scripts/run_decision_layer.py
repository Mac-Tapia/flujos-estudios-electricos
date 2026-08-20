"""
Ejecuta la capa de decisión sobre un JSON exportado (o checkpoint).

No conecta a PowerFactory — solo consume resultados ya exportados.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.contracts import file_sha256, runtime_metadata  # noqa: E402
from flujos.decision_layer import DecisionConfig, Technique, run_decision_layer  # noqa: E402
from flujos.decision_layer.economics import load_economic_catalog  # noqa: E402
from flujos.utils.logging_config import setup_logging  # noqa: E402


def _load_results(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or "scenarios" not in payload:
        raise ValueError(
            f"JSON inválido en {path}: se espera objeto con clave 'scenarios'."
        )
    return payload


def _resolve_input(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    checkpoint = config.JSON_DIR / "studies_checkpoint.json"
    if checkpoint.is_file():
        return checkpoint
    candidates = sorted(
        config.JSON_DIR.glob("studies_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if candidates:
        return candidates[0]
    raise FileNotFoundError(
        "No se encontró JSON de estudios. Pase --input o ejecute primero:\n"
        "  python scripts/run_all_studies.py"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Capa de decisión multicriterio sobre resultados exportados"
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="JSON consolidado (default: checkpoint o último studies_*.json)",
    )
    parser.add_argument(
        "--mcdm",
        choices=("weights", "topsis", "pareto", "vikor"),
        default="weights",
        help="Método MCDM (default: weights)",
    )
    parser.add_argument(
        "--weight-method",
        choices=("equal", "explicit", "critic", "entropy", "ahp"),
        default="equal",
        help="Cómo obtener pesos de criterios (default: equal)",
    )
    parser.add_argument(
        "--pipeline",
        choices=("direct", "nsga2_topsis", "nsga2_vikor"),
        default="direct",
        help="direct | nsga2_topsis | nsga2_vikor (literatura NSGA-II -> MCDM)",
    )
    parser.add_argument(
        "--ranking-mode",
        choices=("complete", "preliminary"),
        default="complete",
        help=(
            "complete exige todos los criterios; preliminary usa solo criterios "
            "comparables y requiere --min-criteria-coverage"
        ),
    )
    parser.add_argument(
        "--min-criteria-coverage",
        type=float,
        default=None,
        help="Cobertura comparable mínima (0, 1] para ranking preliminar",
    )
    parser.add_argument(
        "--techniques",
        nargs="*",
        default=None,
        help="Subconjunto: ml cnn gnn evolutionary generative (default: todas)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Ruta de salida JSON (default: outputs/json/decision_*.json)",
    )
    parser.add_argument(
        "--economic-catalog",
        type=Path,
        default=None,
        help=(
            "CSV con CAPEX/OPEX/beneficios auditables; el proxy nunca se convierte "
            "a moneda"
        ),
    )
    args = parser.parse_args(argv)

    config.load_config()
    config.ensure_output_dirs()
    logger = setup_logging(config.LOG_DIR)

    try:
        in_path = _resolve_input(args.input)
        logger.info("Entrada: %s", in_path)
        results = _load_results(in_path)
        economic_catalog = (
            load_economic_catalog(args.economic_catalog)
            if args.economic_catalog is not None
            else None
        )

        techniques: list[Technique] | None = None
        if args.techniques is not None:
            techniques = list(args.techniques)  # type: ignore[arg-type]

        cfg = DecisionConfig(
            techniques=techniques
            if techniques is not None
            else list(DecisionConfig().techniques),
            mcdm_method=args.mcdm,
            weight_method=args.weight_method,
            pipeline_mode=args.pipeline,
            ranking_mode=args.ranking_mode,
            minimum_criteria_coverage=args.min_criteria_coverage,
            economic_catalog=economic_catalog,
        )
        decision = run_decision_layer(results, cfg)
        decision["provenance"] = {
            **runtime_metadata(),
            "input_file": str(in_path.resolve()),
            "input_sha256": file_sha256(in_path),
            "economic_catalog_file": (
                str(args.economic_catalog.resolve())
                if args.economic_catalog is not None
                else None
            ),
            "economic_catalog_sha256": (
                file_sha256(args.economic_catalog)
                if args.economic_catalog is not None
                else None
            ),
            "powerfactory_reevaluated": False,
            "fitness_kind": "offline_proxy",
            "warning": (
                "El ranking es apoyo a la decisión. La alternativa seleccionada debe "
                "reevaluarse en PowerFactory antes de aprobar una inversión."
            ),
        }

        from datetime import datetime, timezone

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        out_path = args.output or (config.JSON_DIR / f"decision_{stamp}.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(decision, indent=2, default=str),
            encoding="utf-8",
        )
        logger.info("Decisión escrita: %s", out_path)

        if not decision.get("valid", False):
            error = decision.get("error") or {}
            print(
                f"ERROR [{error.get('code', 'invalid_decision')}]: "
                f"{error.get('message', 'No se pudo construir el ranking.')}",
                file=sys.stderr,
            )
            print(f"Diagnóstico: {out_path}", file=sys.stderr)
            return 2

        ranking = decision.get("ranking") or []
        utilities = (decision.get("mcdm") or {}).get("utilities") or {}
        print(f"Método MCDM: {args.mcdm} | pesos: {args.weight_method} | pipeline: {args.pipeline}")
        sp = decision.get("solution_proposals") or {}
        norms = sp.get("norms") or {}
        if norms:
            print(f"Normativa: {norms.get('profile')} — {norms.get('label')}")
        geo = sp.get("geography") or {}
        if geo:
            print(f"KML: {geo.get('kml')}")
            print(f"Mapa: {geo.get('map_html')}")
            print(f"Google Earth: {geo.get('google_earth_url')}")
        print(f"Escenarios rankeados ({len(ranking)}):")
        for i, name in enumerate(ranking, start=1):
            u = utilities.get(name)
            u_str = f"{u:.4f}" if isinstance(u, (int, float)) else "?"
            print(f"  {i}. {name}  utility={u_str}")
        print(f"Salida: {out_path}")
        print(f"ADVERTENCIA: {decision['provenance']['warning']}")
        return 0
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        logger.error("%s", exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
