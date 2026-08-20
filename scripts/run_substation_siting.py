#!/usr/bin/env python
"""Ejecuta ubicación óptima de SE (Voronoi + densidad).

Uso:
  python scripts/run_substation_siting.py
  python scripts/run_substation_siting.py --offline   # solo CSV, sin PowerFactory
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Ubicación óptima SE (Voronoi)")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Usar solo CSV fallback (sin conectar PowerFactory)",
    )
    args = parser.parse_args()

    from flujos import config
    from flujos.studies.substation_siting import run

    config.ensure_output_dirs()

    if args.offline:
        result = run(None)
    else:
        from flujos.bridge import activate_project, connect

        bridge = connect()
        activate_project(bridge)
        result = bridge.run_substation_siting()

    out = config.JSON_DIR / "substation_siting_last.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    summary = result.get("summary") or {}
    print(f"status={result.get('status')} source={summary.get('source')}")
    print(f"k={summary.get('k')} imbalance_pct={summary.get('imbalance_pct')}")
    print(f"geo={result.get('geo')}")
    print(f"json={out}")
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
