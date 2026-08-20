"""
Auto-detect DigSILENT PowerFactory under Program Files.

Escribe config/detected_paths.json. Si hay varias instalaciones, lista todas
y selecciona la más reciente por defecto (--index para elegir).
No toca licencias ni el Python del sistema.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Permitir ejecución sin instalar el paquete
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from flujos import config  # noqa: E402
from flujos.utils.detection import (  # noqa: E402
    find_installations,
    pick_installation,
    validate_python_compatibility,
    write_detected_paths,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Detectar instalación PowerFactory")
    parser.add_argument(
        "--index",
        type=int,
        default=None,
        help="Índice 0-based de la instalación a usar (default: la más reciente)",
    )
    parser.add_argument(
        "--check-python",
        action="store_true",
        help="Validar compatibilidad del Python activo con la instalación elegida",
    )
    args = parser.parse_args()

    installs = find_installations()
    if not installs:
        print("No se encontró PowerFactory bajo Program Files / Program Files (x86).")
        return 1

    print("Instalaciones PowerFactory detectadas:\n")
    for i, item in enumerate(installs):
        print(f"  [{i}] {item.path}")
        print(f"      Python bindings: {item.python_versions or '(ninguno)'}")

    chosen = pick_installation(installs, prefer_latest=True, index=args.index)
    out = write_detected_paths(
        config.DETECTED_PATHS_FILE,
        chosen,
        installs,
        config.POWERFACTORY_PROJECT_NAME,
    )
    print(f"\nSelección: {chosen.path}")
    print(f"Escrito: {out}")

    if args.check_python:
        try:
            validate_python_compatibility(chosen)
            print(f"Python activo compatible: {sys.version.split()[0]} ({sys.executable})")
        except RuntimeError as exc:
            print(f"\nINCOMPATIBILIDAD:\n{exc}")
            return 2
    else:
        print(
            "\nSiguiente paso: use Python 3.11 (o una versión de la lista) en el venv del proyecto:\n"
            "  py -3.11 -m venv .venv\n"
            "  .venv\\Scripts\\activate\n"
            "  pip install -e \".[dev]\"\n"
            "  python scripts/detect_powerfactory.py --check-python"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
