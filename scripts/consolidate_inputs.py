"""CLI para producir el contrato único de entrada del proyecto."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos.ingestion import ConsolidationError, consolidate_inputs  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Consolidar entradas eléctricas heterogéneas")
    parser.add_argument("inputs", nargs="+", help="Archivos o paquetes ZIP")
    parser.add_argument("--output", default="data/processed/unified_model.json")
    parser.add_argument("--system-id", help="Identificador si la fuente no lo declara")
    parser.add_argument("--revision", help="Revisión/escenario si la fuente no lo declara")
    parser.add_argument("--allow-incomplete", action="store_true", help="Generar informe no apto aunque existan errores")
    args = parser.parse_args()
    try:
        result = consolidate_inputs(args.inputs, args.output, system_id=args.system_id, revision=args.revision, strict=not args.allow_incomplete)
    except ConsolidationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"Modelo unificado: {Path(args.output).resolve()}")
    print(f"Sistema={result['system_id']} revisión={result['revision']} fuentes={result['validation']['source_count']} listo={result['ready_for_modules']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
