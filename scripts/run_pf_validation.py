"""Ejecuta las pruebas PowerFactory en un proceso aislado y acotado.

El runner se niega a iniciar si ya existe una instancia PowerFactory: así no
interfiere con una sesión interactiva ni con cambios sin guardar. Solo termina
el árbol de procesos que él mismo creó si vence el timeout.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _powerfactory_is_running() -> bool:
    completed = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq PowerFactory.exe", "/NH"],
        check=False,
        capture_output=True,
        text=True,
    )
    return "PowerFactory.exe" in completed.stdout


def _terminate_own_tree(pid: int) -> None:
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        check=False,
        capture_output=True,
        text=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validación aislada con PowerFactory")
    parser.add_argument("--project", default="MV Distribution Network")
    parser.add_argument("--user", default="Lenovo Legion")
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    args = parser.parse_args(argv)

    if args.timeout_seconds < 30:
        parser.error("--timeout-seconds debe ser >= 30")
    if _powerfactory_is_running():
        print(
            "ERROR: PowerFactory ya está abierto. Guarde y cierre la sesión "
            "interactiva antes de ejecutar estas pruebas.",
            file=sys.stderr,
        )
        return 4

    python = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        python = Path(sys.executable)
    env = os.environ.copy()
    env.update(
        {
            "FLUJOS_RUN_PF_INTEGRATION": "1",
            "FLUJOS_TEST_PROJECT": args.project,
            "POWERFACTORY_PROJECT_NAME": args.project,
            "POWERFACTORY_USER": args.user,
        }
    )
    if args.extended:
        env["FLUJOS_RUN_PF_EXTENDED"] = "1"

    command = [
        str(python),
        "-m",
        "pytest",
        "tests/integration/test_powerfactory_live.py",
        "-vv",
        "-s",
    ]
    process = subprocess.Popen(command, cwd=REPO_ROOT, env=env)
    try:
        return process.wait(timeout=args.timeout_seconds)
    except subprocess.TimeoutExpired:
        _terminate_own_tree(process.pid)
        print(
            f"ERROR: timeout de {args.timeout_seconds}s; se terminó únicamente "
            "el árbol de procesos de esta validación.",
            file=sys.stderr,
        )
        return 124
    except KeyboardInterrupt:
        _terminate_own_tree(process.pid)
        print("Validación cancelada; se terminó su árbol de procesos.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
