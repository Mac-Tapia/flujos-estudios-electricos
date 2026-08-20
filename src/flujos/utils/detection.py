"""
Auto-detección de instalaciones DIgSILENT PowerFactory.

Escanea Program Files (y x86), lista carpetas PowerFactory * y subcarpetas Python\\.
No toca licencias ni el Python del sistema.
"""

from __future__ import annotations

import json
import platform
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SEARCH_ROOTS = (
    Path(r"C:\Program Files"),
    Path(r"C:\Program Files (x86)"),
)
PF_FOLDER_PATTERN = re.compile(r"^PowerFactory\s", re.IGNORECASE)
# Evitar LicenceManager y similares
PF_SKIP = re.compile(r"Licence|License|Manager", re.IGNORECASE)


@dataclass
class PowerFactoryInstall:
    path: str
    name: str
    python_versions: list[str] = field(default_factory=list)

    @property
    def python_root(self) -> Path:
        return Path(self.path) / "Python"

    def bindings_dir(self, version: str) -> Path:
        return self.python_root / version


def find_installations() -> list[PowerFactoryInstall]:
    """Escanea C:\\Program Files\\ y x86 buscando DIgSILENT\\PowerFactory *."""
    found: list[PowerFactoryInstall] = []
    for root in SEARCH_ROOTS:
        digsilent = root / "DIgSILENT"
        if not digsilent.is_dir():
            continue
        for child in sorted(digsilent.iterdir(), key=lambda p: p.name):
            if not child.is_dir():
                continue
            if not PF_FOLDER_PATTERN.search(child.name):
                continue
            if PF_SKIP.search(child.name):
                continue
            # Exigir ejecutable real (evita carpetas vacías / restos de install)
            if not (child / "PowerFactory.exe").is_file():
                continue
            python_dirs: list[str] = []
            py_root = child / "Python"
            if py_root.is_dir():
                python_dirs = sorted(
                    p.name for p in py_root.iterdir() if p.is_dir() and _looks_like_py_ver(p.name)
                )
            found.append(
                PowerFactoryInstall(
                    path=str(child),
                    name=child.name,
                    python_versions=python_dirs,
                )
            )
    return found


def _looks_like_py_ver(name: str) -> bool:
    return bool(re.match(r"^3\.\d+$", name))


def pick_installation(
    installs: list[PowerFactoryInstall],
    *,
    prefer_latest: bool = True,
    index: int | None = None,
) -> PowerFactoryInstall:
    if not installs:
        raise RuntimeError(
            "No se encontró ninguna instalación PowerFactory bajo "
            r"C:\Program Files\DIgSILENT ni C:\Program Files (x86)\DIgSILENT."
        )
    if index is not None:
        if index < 0 or index >= len(installs):
            raise IndexError(f"Índice de instalación inválido: {index}")
        return installs[index]
    # Por defecto la última (suele ser la versión más reciente al ordenar por nombre)
    return installs[-1] if prefer_latest else installs[0]


def current_python_version_tag() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def is_64bit_python() -> bool:
    return platform.architecture()[0] == "64bit" or sys.maxsize > 2**32


def validate_python_compatibility(install: PowerFactoryInstall) -> None:
    """
    Valida que el intérprete activo coincida con un binding PowerFactory
    (misma versión menor y arquitectura 64-bit). Detiene con mensaje claro si no.
    """
    if not is_64bit_python():
        raise RuntimeError(
            "PowerFactory requiere Python 64-bit. El intérprete actual no es 64-bit. "
            "Cree un venv del proyecto con Python 64-bit compatible."
        )
    tag = current_python_version_tag()
    supported = install.python_versions
    if not supported:
        raise RuntimeError(
            f"La instalación {install.path} no tiene subcarpetas Python\\ detectadas. "
            "Verifique la instalación de PowerFactory."
        )
    if tag not in supported:
        raise RuntimeError(
            f"Incompatibilidad de Python: el entorno activo es {tag} "
            f"({sys.executable}), pero PowerFactory en\n  {install.path}\n"
            f"soporta: {', '.join(supported)}.\n"
            f"Cree/active un venv del proyecto con una de esas versiones "
            f"(recomendado: {supported[-1]}), por ejemplo:\n"
            f"  py -{supported[-1]} -m venv .venv\n"
            f"  .venv\\Scripts\\activate\n"
            f"  pip install -e \".[dev]\""
        )


def write_detected_paths(
    out_path: Path,
    selected: PowerFactoryInstall,
    all_installs: list[PowerFactoryInstall],
    project_name: str,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "selected": asdict(selected),
        "all": [asdict(i) for i in all_installs],
        "project_name": project_name,
        "host_python": {
            "version": current_python_version_tag(),
            "executable": sys.executable,
            "is_64bit": is_64bit_python(),
        },
    }
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path


def load_detected_paths(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
