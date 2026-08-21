"""CLI del paquete flujos."""

from __future__ import annotations

import argparse
import runpy
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


_COMMAND_SCRIPTS = {
    "detect": "detect_powerfactory.py",
    "run": "run_open_pipeline.py",
    "powerfactory-run": "run_all_studies.py",
    "decide": "run_decision_layer.py",
    "consolidate": "consolidate_inputs.py",
    "open-run": "run_open_pipeline.py",
    "auto": "run_automatic_pipeline.py",
    "pide": "run_pide_planning.py",
    "pide-data": "validate_pide_data.py",
    "pide-powerfactory": "run_pide_powerfactory.py",
    "pide-review": "review_pide.py",
    "pide-real": "run_pide_real_workflow.py",
}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="flujos",
        # Windows often uses a legacy console encoding such as cp1252.
        description="Estudios abiertos pandapower + GridLAB-D + PINN",
    )
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("detect", help="Detectar instalación PowerFactory")
    sub.add_parser("run", help="Ejecutar flujo abierto pandapower + GridLAB-D")
    sub.add_parser("powerfactory-run", help="Flujo legado opcional de PowerFactory")
    sub.add_parser("consolidate", help="Calificar y unificar archivos de entrada")
    sub.add_parser("open-run", help="Ejecutar pandapower + GridLAB-D sin PowerFactory")
    sub.add_parser("auto", help="Ejecutar todo: descubrir, consolidar, simular y validar")
    sub.add_parser(
        "pide",
        help="Planeamiento de distribución a 20 años y PIDE de 4 años",
        add_help=False,
    )
    sub.add_parser("pide-data", help="Validar o crear formatos de datos reales PIDE", add_help=False)
    sub.add_parser("pide-powerfactory", help="Ejecutar Study Cases PIDE en PowerFactory", add_help=False)
    sub.add_parser("pide-review", help="Preparar revisión y adjuntar firma profesional", add_help=False)
    sub.add_parser("pide-real", help="Ejecutar datos reales, PowerFactory, PIDE y revisión", add_help=False)
    sub.add_parser(
        "decide",
        help="Capa de decisión sobre JSON exportado (sin PowerFactory)",
    )
    sub.add_parser("version", help="Mostrar versión")
    sub.add_parser("doctor", help="Validar preparacion para produccion")

    args, rest = parser.parse_known_args(argv)

    if args.cmd == "version":
        from flujos import __version__

        print(__version__)
        return

    if args.cmd == "doctor":
        from flujos.utils.doctor import main as doctor_main

        raise SystemExit(doctor_main(rest))

    if args.cmd in _COMMAND_SCRIPTS:
        script = _repo_root() / "scripts" / _COMMAND_SCRIPTS[args.cmd]
        sys.argv = [str(script), *rest]
        runpy.run_path(str(script), run_name="__main__")
        return

    parser.print_help()
    print("\nTambién puede ejecutar:")
    print("  python scripts/detect_powerfactory.py")
    print("  python scripts/run_all_studies.py")
    print("  python scripts/run_decision_layer.py --input outputs/json/....json")
    print("  flujos pide entrada.json --output-dir outputs/pide")


if __name__ == "__main__":
    main()
