"""Diagnostico automatizable de preparacion para operacion."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from typing import Any

from flujos import config
from flujos.utils.detection import (
    current_python_version_tag,
    find_installations,
    is_64bit_python,
    validate_python_compatibility,
)


def _check(name: str, ok: bool, detail: str, *, required: bool = True) -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "required": required, "detail": detail}


def run_doctor(*, live: bool = False) -> dict[str, Any]:
    """Ejecuta controles locales y, con ``live``, una conexion real a PF."""
    checks: list[dict[str, Any]] = []
    version_ok = sys.version_info[:2] in {(3, 11), (3, 12)}
    checks.append(
        _check("python_version", version_ok, platform.python_version())
    )
    checks.append(
        _check("python_64bit", is_64bit_python(), platform.architecture()[0])
    )

    try:
        settings = config.load_settings()
        checks.append(_check("settings_yaml", isinstance(settings, dict), str(config.CONFIG_DIR / "settings.yaml")))
    except Exception as exc:
        settings = {}
        checks.append(_check("settings_yaml", False, str(exc)))

    norms_name = (settings.get("norms") or {}).get("file", "norms.yaml")
    norms_path = config.CONFIG_DIR / str(norms_name)
    checks.append(_check("norms_file", norms_path.is_file(), str(norms_path)))
    checks.append(
        _check(
            "project_name",
            bool(config.get_project_name().strip()),
            config.get_project_name() or "vacio",
        )
    )

    try:
        config.ensure_output_dirs()
        writable = all(path.is_dir() for path in (config.OUTPUTS_DIR, config.LOG_DIR, config.JSON_DIR))
        checks.append(_check("output_directories", writable, str(config.OUTPUTS_DIR)))
    except OSError as exc:
        checks.append(_check("output_directories", False, str(exc)))

    installs = find_installations()
    checks.append(
        _check(
            "powerfactory_installation",
            bool(installs),
            ", ".join(item.path for item in installs) or "no detectada",
        )
    )
    compatible = False
    compatibility_detail = f"Python {current_python_version_tag()}"
    if installs:
        try:
            validate_python_compatibility(installs[-1])
            compatible = True
            compatibility_detail += f" compatible con {installs[-1].name}"
        except RuntimeError as exc:
            compatibility_detail = str(exc)
    checks.append(_check("powerfactory_bindings", compatible, compatibility_detail))

    inventory: dict[str, int] | None = None
    if live and all(c["ok"] for c in checks if c["required"]):
        from flujos.bridge import PowerFactoryBridge

        bridge = PowerFactoryBridge(show_gui=False, allow_command_creation=False)
        try:
            bridge.connect()
            bridge.activate_project(config.get_project_name())
            inventory = bridge.network_inventory()
            network_ok = inventory.get("buses", 0) > 0 and inventory.get("lines", 0) > 0
            checks.append(_check("live_project_inventory", network_ok, json.dumps(inventory)))
        except Exception as exc:
            checks.append(_check("live_project_inventory", False, str(exc)))
        finally:
            bridge.disconnect()
    elif live:
        checks.append(_check("live_project_inventory", False, "omitido por fallas previas"))

    failures = [item for item in checks if item["required"] and not item["ok"]]
    return {
        "ok": not failures,
        "mode": "live" if live else "local",
        "checks": checks,
        "failures": len(failures),
        "inventory": inventory,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnostico de preparacion productiva")
    parser.add_argument("--live", action="store_true", help="Abrir PowerFactory y validar el proyecto")
    parser.add_argument("--json", action="store_true", help="Emitir JSON para automatizacion")
    args = parser.parse_args(argv)
    report = run_doctor(live=args.live)
    if args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        print(f"flujos doctor ({report['mode']}): {'OK' if report['ok'] else 'FAIL'}")
        for item in report["checks"]:
            marker = "OK" if item["ok"] else "FAIL"
            print(f"  [{marker}] {item['name']}: {item['detail']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
