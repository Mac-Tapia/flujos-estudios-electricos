"""
Configuración del proyecto.

- POWERFACTORY_PROJECT_NAME: único lugar del nombre del modelo (ActivateProject).
- Rutas detectadas: config/detected_paths.json (generado por detect_powerfactory).
Nunca hardcodear rutas de PowerFactory ni el nombre del proyecto en el bridge.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# PowerFactory project/user — usar en app.ActivateProject()/GetApplicationExt().
# Los defaults corresponden al modelo de integración solicitado. Se pueden
# sobrescribir mediante .env sin modificar el repositorio.
DEFAULT_POWERFACTORY_PROJECT_NAME = "MV Distribution Network"
DEFAULT_POWERFACTORY_USER = "Lenovo Legion"
POWERFACTORY_PROJECT_NAME = DEFAULT_POWERFACTORY_PROJECT_NAME
POWERFACTORY_USER: str | None = DEFAULT_POWERFACTORY_USER

# Rutas relativas al repo
REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
DATA_DIR = REPO_ROOT / "data"
OUTPUTS_DIR = REPO_ROOT / "outputs"
LOG_DIR = OUTPUTS_DIR / "logs"
EXCEL_DIR = OUTPUTS_DIR / "excel"
CSV_DIR = OUTPUTS_DIR / "csv"
JSON_DIR = OUTPUTS_DIR / "json"
DETECTED_PATHS_FILE = CONFIG_DIR / "detected_paths.json"

STUDY_TYPES = (
    "load_flow",
    "short_circuit",
    "reliability",
    "stability",
    "protection_coordination",
    "network_planning_optimization",
    "demand",
    "substation_siting",
    "load_transfer",
)

# Rellenados al cargar detected_paths / .env
POWERFACTORY_PATH: str | None = None
POWERFACTORY_PYTHON_VERSION: str | None = None
SHOW_GUI: bool = False


def _apply_detected(payload: dict[str, Any]) -> None:
    global POWERFACTORY_PATH, POWERFACTORY_PYTHON_VERSION, POWERFACTORY_PROJECT_NAME
    selected = payload.get("selected") or {}
    if selected.get("path"):
        POWERFACTORY_PATH = selected["path"]
    versions = selected.get("python_versions") or []
    if versions:
        # Preferir la versión que coincida con el intérprete activo si está soportada
        import sys

        tag = f"{sys.version_info.major}.{sys.version_info.minor}"
        POWERFACTORY_PYTHON_VERSION = tag if tag in versions else versions[-1]
    if payload.get("project_name"):
        POWERFACTORY_PROJECT_NAME = str(payload["project_name"])


def load_config(*, reload_dotenv: bool = True) -> None:
    """Carga .env y config/detected_paths.json sobre las constantes del módulo."""
    global POWERFACTORY_PATH, POWERFACTORY_PYTHON_VERSION
    global POWERFACTORY_PROJECT_NAME, POWERFACTORY_USER, SHOW_GUI

    # Evita que un override de una llamada anterior quede pegado en el proceso.
    POWERFACTORY_PATH = None
    POWERFACTORY_PYTHON_VERSION = None
    POWERFACTORY_PROJECT_NAME = DEFAULT_POWERFACTORY_PROJECT_NAME
    POWERFACTORY_USER = DEFAULT_POWERFACTORY_USER
    SHOW_GUI = False

    if reload_dotenv:
        load_dotenv(REPO_ROOT / ".env")

    env_path = os.getenv("POWERFACTORY_PATH", "").strip()
    env_project = os.getenv("POWERFACTORY_PROJECT_NAME", "").strip()
    env_user = os.getenv("POWERFACTORY_USER", "").strip()
    show = os.getenv("POWERFACTORY_SHOW_GUI", "").strip().lower()

    # Precedencia: defaults < detected_paths.json < variables de entorno.
    if DETECTED_PATHS_FILE.is_file():
        import json

        payload = json.loads(DETECTED_PATHS_FILE.read_text(encoding="utf-8"))
        _apply_detected(payload)

    if env_path:
        POWERFACTORY_PATH = env_path
    if env_project:
        POWERFACTORY_PROJECT_NAME = env_project
    if env_user:
        POWERFACTORY_USER = env_user
    SHOW_GUI = show in {"1", "true", "yes"}


def get_powerfactory_path() -> str:
    load_config()
    if not POWERFACTORY_PATH:
        raise RuntimeError(
            "POWERFACTORY_PATH no configurado. Ejecute primero:\n"
            "  python scripts/detect_powerfactory.py"
        )
    return POWERFACTORY_PATH


def get_project_name() -> str:
    load_config()
    return POWERFACTORY_PROJECT_NAME


def get_powerfactory_user() -> str | None:
    """Usuario de la base de datos PowerFactory para modo engine."""
    load_config()
    return POWERFACTORY_USER


def ensure_output_dirs() -> None:
    for d in (
        LOG_DIR,
        EXCEL_DIR,
        CSV_DIR,
        JSON_DIR,
        OUTPUTS_DIR / "geo",
        OUTPUTS_DIR / "pide",
        DATA_DIR / "raw",
        DATA_DIR / "processed",
        DATA_DIR / "reference",
    ):
        d.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict[str, Any]:
    """Carga config/settings.yaml con override opcional config/local.yaml."""
    import yaml

    data: dict[str, Any] = {}
    settings_path = CONFIG_DIR / "settings.yaml"
    if settings_path.is_file():
        data = yaml.safe_load(settings_path.read_text(encoding="utf-8")) or {}
    local_path = CONFIG_DIR / "local.yaml"
    if local_path.is_file():
        local = yaml.safe_load(local_path.read_text(encoding="utf-8")) or {}
        if isinstance(local, dict):
            for key, val in local.items():
                if isinstance(val, dict) and isinstance(data.get(key), dict):
                    merged = dict(data[key])
                    merged.update(val)
                    data[key] = merged
                else:
                    data[key] = val
    return data


def study_section(name: str) -> dict[str, Any]:
    """Sección de estudio en settings (reliability / stability / substation_siting)."""
    settings = load_settings()
    section = settings.get(name)
    return dict(section) if isinstance(section, dict) else {}


# Carga inicial suave (sin fallar si aún no hay detection)
try:
    load_config()
except Exception:
    pass
