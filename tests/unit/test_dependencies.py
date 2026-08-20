from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("distribution", "module"),
    [
        ("pandas", "pandas"),
        ("numpy", "numpy"),
        ("scipy", "scipy"),
        ("openpyxl", "openpyxl"),
        ("xlrd", "xlrd"),
        ("pyyaml", "yaml"),
        ("python-dotenv", "dotenv"),
        ("pandapower", "pandapower"),
    ],
)
def test_runtime_dependency_is_declared_and_importable(distribution: str, module: str) -> None:
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8").lower()
    assert distribution in requirements
    assert distribution in pyproject
    assert importlib.util.find_spec(module) is not None


def test_optional_ml_dependencies_are_declared() -> None:
    requirements = (ROOT / "requirements-ml.txt").read_text(encoding="utf-8").lower()
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8").lower()
    for distribution in ("scikit-learn", "torch"):
        assert distribution in requirements
        assert distribution in pyproject


def test_development_dependencies_are_declared() -> None:
    requirements = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").lower()
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8").lower()
    for distribution in ("pytest", "pytest-cov", "ruff", "mypy"):
        assert distribution in requirements
        assert distribution in pyproject
