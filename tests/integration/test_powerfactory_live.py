"""Smoke tests opt-in contra la instalación PowerFactory local."""

import os

import pytest

from flujos.bridge import PowerFactoryBridge
from flujos.contracts import StudyStatus

pytestmark = pytest.mark.powerfactory


@pytest.fixture(scope="session")
def live_bridge():
    if os.getenv("FLUJOS_RUN_PF_INTEGRATION") != "1":
        pytest.skip("Defina FLUJOS_RUN_PF_INTEGRATION=1 para habilitar PowerFactory")
    bridge = PowerFactoryBridge(show_gui=False, allow_command_creation=False)
    assert bridge.preflight()["ok"]
    bridge.connect()
    project = os.getenv("FLUJOS_TEST_PROJECT", "MV Distribution Network")
    active = bridge.activate_project(project)
    assert getattr(active, "loc_name", None) == project
    try:
        yield bridge
    finally:
        bridge.disconnect()


def test_project_inventory_and_scenarios(live_bridge):
    inventory = live_bridge.network_inventory()
    assert inventory["buses"] > 0
    assert inventory["lines"] > 0
    assert any(s.kind == "StudyCase" for s in live_bridge.list_scenarios())


def test_load_flow_contract_and_restore(live_bridge):
    scenarios = [s for s in live_bridge.list_scenarios() if s.kind == "StudyCase"]
    assert scenarios
    selected = next(
        (s for s in scenarios if "base" in s.key.lower()),
        scenarios[0],
    )
    original = live_bridge.app.GetActiveStudyCase()
    original_name = getattr(original, "loc_name", None)
    live_bridge.remember_original_case()
    try:
        live_bridge.activate_scenario(selected)
        with live_bridge.preserve_operational_state(strict=True) as state_guard:
            result = live_bridge.run_study("load_flow")
        assert result["status"] in {
            StudyStatus.SUCCESS.value,
            StudyStatus.PARTIAL.value,
        }
        assert result["summary"]["converged"] is True
        assert result["records"]
        assert result["data_quality"]["records_total"] == len(result["records"])
        assert state_guard.report.restoration_complete is True
        assert state_guard.report.restore_errors == []
    finally:
        live_bridge.restore_original_case()
    restored = live_bridge.app.GetActiveStudyCase()
    assert getattr(restored, "loc_name", None) == original_name


@pytest.mark.parametrize("study", ["short_circuit", "demand"])
def test_safe_read_only_studies_have_explicit_semantics(live_bridge, study):
    with live_bridge.preserve_operational_state(strict=True) as state_guard:
        result = live_bridge.run_study(study)
    assert state_guard.report.ok is True
    assert result["status"] in {status.value for status in StudyStatus}
    assert result["status"] != StudyStatus.FAILED.value
    assert isinstance(result.get("records"), list)
    assert isinstance(result.get("violations"), list)


@pytest.mark.parametrize(
    "study",
    [
        "reliability",
        "stability",
        "protection_coordination",
        "network_planning_optimization",
        "substation_siting",
        "load_transfer",
    ],
)
def test_extended_studies_restore_state_and_never_fake_success(live_bridge, study):
    if os.getenv("FLUJOS_RUN_PF_EXTENDED") != "1":
        pytest.skip("Defina FLUJOS_RUN_PF_EXTENDED=1 para estudios extendidos")
    with live_bridge.preserve_operational_state(strict=True) as state_guard:
        result = live_bridge.run_study(study)
    assert state_guard.report.ok is True
    assert result["status"] in {status.value for status in StudyStatus}
    assert isinstance(result.get("records"), list)
    assert isinstance(result.get("violations"), list)
    if result["status"] == StudyStatus.SUCCESS.value:
        assert result["data_quality"]["complete"] is True
