"""Package smoke tests (no PowerFactory required)."""

from __future__ import annotations

import os
import subprocess
import sys

from flujos import __version__, config
from flujos.decision_layer import (
    DecisionConfig,
    DecisionLayerNotConfigured,
    build_criteria_matrix,
    require_configured,
)
from flujos.export.results_export import export_excel, to_dataframe
from flujos.utils.detection import current_python_version_tag, find_installations


def test_version():
    assert __version__ == "0.1.0"


def test_cli_help_is_safe_on_legacy_windows_console_encoding():
    """El help debe funcionar aun cuando stdout use cp1252."""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "cp1252"
    completed = subprocess.run(
        [sys.executable, "-m", "flujos.cli", "--help"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "pandapower + GridLAB-D + PINN" in completed.stdout


def test_project_name_in_config():
    assert config.POWERFACTORY_PROJECT_NAME == "MV Distribution Network"
    assert config.POWERFACTORY_USER == "Lenovo Legion"


def test_environment_overrides_detected_project(monkeypatch):
    monkeypatch.setenv("POWERFACTORY_PROJECT_NAME", "Proyecto temporal")
    monkeypatch.setenv("POWERFACTORY_USER", "Usuario temporal")
    config.load_config(reload_dotenv=False)
    assert config.get_project_name() == "Proyecto temporal"
    assert config.get_powerfactory_user() == "Usuario temporal"
    monkeypatch.delenv("POWERFACTORY_PROJECT_NAME")
    monkeypatch.delenv("POWERFACTORY_USER")
    config.load_config(reload_dotenv=False)


def test_study_types_count():
    assert len(config.STUDY_TYPES) == 9
    assert set(config.STUDY_TYPES) == {
        "load_flow",
        "short_circuit",
        "reliability",
        "stability",
        "protection_coordination",
        "network_planning_optimization",
        "demand",
        "substation_siting",
        "load_transfer",
    }


def test_decision_layer_requires_confirmation():
    cfg = DecisionConfig(techniques=[], mcdm_method="confirm_with_user")
    try:
        require_configured(cfg)
        assert False, "should have raised"
    except DecisionLayerNotConfigured:
        pass


def test_build_criteria_matrix():
    sample = {
        "project": config.POWERFACTORY_PROJECT_NAME,
        "scenarios": {
            "2025": {
                "load_flow": {"ok": True, "records": [{"element": "B1"}], "violations": []},
                "short_circuit": {"ok": True, "records": [], "violations": ["x"]},
            }
        },
    }
    matrix = build_criteria_matrix(sample)
    assert "2025" in matrix["criteria_matrix"]
    assert matrix["criteria_matrix"]["2025"]["short_circuit"]["n_violations"] == 1


def test_export_dataframe_and_excel(tmp_path):
    sample = {
        "project": "MV Distribution Network",
        "scenarios": {
            "SC1": {
                "load_flow": {
                    "ok": True,
                    "message": "ok",
                    "records": [{"element": "Barra1", "u_pu": 1.01}],
                    "violations": [],
                }
            }
        },
    }
    df = to_dataframe(sample)
    assert not df.empty
    out = export_excel(sample, tmp_path / "t.xlsx", layout="by_study")
    assert out.is_file()


def test_detection_runs():
    # Puede devolver lista vacía en CI sin PF; solo verifica que no revienta
    installs = find_installations()
    assert isinstance(installs, list)
    assert current_python_version_tag().startswith("3.")
