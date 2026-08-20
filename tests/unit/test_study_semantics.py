"""Estados y trazabilidad conservadores de estudios PowerFactory."""

from __future__ import annotations

from types import SimpleNamespace

from flujos.studies import (
    demand,
    load_transfer,
    network_planning,
    protection,
    reliability,
    short_circuit,
    stability,
    substation_siting,
    voltage_stability,
)


class _Case:
    loc_name = "MV Distribution Network"


class _MissingCommandsApp:
    def GetActiveStudyCase(self):
        return _Case()

    def GetCalcRelevantObjects(self, _name):
        return []

    def GetFromStudyCase(self, _name):
        return None


class _StudyCaseApp(_MissingCommandsApp):
    def __init__(self, command=None):
        self.command = command

    def GetFromStudyCase(self, _name):
        return self.command


class _Object:
    def __init__(self, name: str, **attrs):
        self.loc_name = name
        for key, value in attrs.items():
            setattr(self, key, value)


class _Command:
    iopt_mde = 0
    iopt_allbus = 0

    def __init__(self, class_name: str = "ComShc"):
        self.class_name = class_name

    def GetClassName(self):
        return self.class_name

    def Execute(self):
        return 0


def _bridge(*, buses=None, relays=None, couplers=None, command=None, missing=False):
    app = _MissingCommandsApp() if missing else _StudyCaseApp(command)
    cache = SimpleNamespace(
        buses=list(buses or []),
        lines=[],
        transformers=[],
        generators=[],
        loads=[],
        relays=list(relays or []),
        couplers=list(couplers or []),
        feeders=[],
    )
    bridge = SimpleNamespace(app=app, cache=cache)

    def get_command(_name):
        if missing:
            raise RuntimeError("command/license missing")
        return command

    def execute(cmd, _label):
        code = cmd.Execute()
        if code:
            raise RuntimeError(f"Execute={code}")
        return code

    bridge._get_command = get_command
    bridge._execute = execute
    bridge.refresh_network_cache = lambda: cache
    return bridge


def test_stability_without_rms_is_partial_when_pv_qv_is_available(monkeypatch):
    bridge = _bridge(missing=True)
    monkeypatch.setattr(
        stability,
        "_stability_cfg",
        lambda: {"rms_sim": True, "voltage_stability": {"enabled": True}},
    )
    monkeypatch.setattr(
        voltage_stability,
        "run_voltage_stability",
        lambda _bridge: {
            "pv": {"ok": True, "enabled": True, "p_collapse_mw": 12.0},
            "qv": {"ok": True, "records": [{"bus": "BUS-MV", "u_pu": 0.98}]},
            "p_collapse_mw": 12.0,
        },
    )

    result = stability.run(bridge)

    assert result["status"] == "partial"
    assert result["ok"] is False
    assert result["command_used"] is None
    assert result["coverage"]["blocks"] == {
        "rms": "not_available",
        "voltage_stability": "success",
    }
    assert result["validation_level"] == "pv_qv_screening_without_rms"


def test_stability_without_rms_or_other_block_is_not_available(monkeypatch):
    bridge = _bridge(missing=True)
    monkeypatch.setattr(
        stability,
        "_stability_cfg",
        lambda: {"rms_sim": True, "voltage_stability": {"enabled": False}},
    )

    result = stability.run(bridge)

    assert result["status"] == "not_available"
    assert result["ok"] is False
    assert result["coverage"]["ratio"] == 0.0
    assert result["validation_level"] == "unvalidated"


def test_cominc_alone_is_not_treated_as_rms_simulation(monkeypatch):
    bridge = _bridge(command=_Command("ComInc"))

    def only_initialization(name):
        if name == "ComInc":
            return bridge.app.command
        raise RuntimeError(f"{name} missing")

    bridge._get_command = only_initialization
    monkeypatch.setattr(
        stability,
        "_stability_cfg",
        lambda: {"rms_sim": True, "voltage_stability": {"enabled": False}},
    )

    result = stability.run(bridge)

    assert result["status"] == "not_available"
    assert result["command_used"] is None
    assert result["coverage"]["blocks"]["rms"] == "not_available"


def test_relay_inventory_is_partial_not_success():
    relay = _Object("R-01", outserv=0)
    bridge = _bridge(relays=[relay], missing=True)

    result = protection.run(bridge)

    assert result["status"] == "partial"
    assert result["ok"] is False
    assert result["calculation_method"] == "relay_inventory_only"
    assert result["coverage"]["coordination_executed"] is False
    assert result["validation_level"] == "inventory_only"


def test_native_protection_preserves_zero_trip_but_remains_partial_without_pairs():
    command = _Command("ComProtect")
    relay = _Object("R-01", outserv=0, **{"s:Trip": 0, "s:ttrip": 0.25})
    bridge = _bridge(relays=[relay], command=command)

    result = protection.run(bridge)

    assert result["status"] == "partial"
    assert result["ok"] is False
    assert result["records"][0]["trip"] == 0
    assert result["coverage"]["relays_with_results"] == 1
    assert result["coverage"]["coordination_pairs_validated"] == 0


def test_reliability_missing_command_is_not_available():
    result = reliability.run(_bridge(missing=True))
    assert result["status"] == "not_available"
    assert result["ok"] is False
    assert result["validation_level"] == "unvalidated"


def test_reliability_without_indices_is_partial_not_success(monkeypatch):
    bridge = _bridge(command=_Command("ComRel"))
    monkeypatch.setattr(
        "flujos.studies.reliability_compositions.run_all",
        lambda _bridge: {
            "compositions": {"ok": True, "records": [], "n_compositions": 0},
            "state_enumeration": {"ok": True, "records": [], "status": "ok"},
        },
    )
    result = reliability.run(bridge)
    assert result["status"] == "partial"
    assert result["ok"] is False
    assert result["data_quality"]["complete"] is False
    assert result["coverage"]["records_with_indices"] == 0


def test_demand_without_loads_is_not_applicable():
    result = demand.run(_bridge())
    assert result["status"] == "not_applicable"
    assert result["ok"] is False
    assert result["data_quality"]["complete"] is False


def test_demand_without_growth_evidence_is_partial():
    bridge = _bridge()
    bridge.cache.loads = [_Object("LOAD-1", plini=2.0, qlini=0.5, outserv=0)]
    result = demand.run(bridge)
    assert result["status"] == "partial"
    assert result["coverage"]["loads_with_power"] == 1
    assert result["coverage"]["loads_with_growth"] == 0


def test_substation_siting_without_points_is_not_available(monkeypatch):
    monkeypatch.setattr(
        substation_siting,
        "_siting_cfg",
        lambda: {"k": 3, "reserve_factor": 1.25},
    )
    monkeypatch.setattr(
        substation_siting,
        "_collect_load_points",
        lambda _bridge, _cfg: ([], "none"),
    )
    result = substation_siting.run(None)
    assert result["status"] == "not_available"
    assert result["ok"] is False


def test_load_transfer_without_ties_is_not_applicable(monkeypatch):
    bridge = _bridge()
    monkeypatch.setattr(load_transfer, "_quick_ldf", lambda _bridge: True)
    monkeypatch.setattr(load_transfer, "_try_native", lambda _bridge: {})
    monkeypatch.setattr(load_transfer, "_open_tie_candidates", lambda _bridge, _limit: [])
    monkeypatch.setattr(load_transfer, "_collect_feeders", lambda _bridge: [])
    result = load_transfer.run(bridge)
    assert result["status"] == "not_applicable"
    assert result["ok"] is False


def test_network_planning_missing_loading_is_partial(monkeypatch):
    bridge = _bridge()
    bridge.cache.lines = [_Object("LINE-1")]
    monkeypatch.setattr(
        "flujos.studies.load_flow.run",
        lambda _bridge: {"status": "success", "ok": True},
    )
    monkeypatch.setattr(network_planning, "list_available_optimization_commands", lambda _: [])
    result = network_planning.run(bridge)
    assert result["status"] == "partial"
    assert result["ok"] is False
    assert result["coverage"]["assets_with_loading"] == 0


def test_short_circuit_checks_explicit_interrupting_capacity():
    bus = _Object(
        "BUS-MV",
        outserv=0,
        interrupting_capacity_ka=16.0,
        **{"m:Ikss": 20.0, "m:Ip": 42.0, "m:Skss": 381.0},
    )
    bridge = _bridge(buses=[bus], command=_Command())

    result = short_circuit.run(bridge)

    assert result["status"] == "success"
    assert result["command_used"] == "ComShc"
    assert result["records"][0]["interrupting_capacity_checked"] is True
    assert result["records"][0]["interrupting_capacity_ok"] is False
    assert result["coverage"]["interrupting_capacity_checks"] == 1
    assert any("20.000 kA > 16.000 kA" in item for item in result["violations"])


def test_short_circuit_without_capacity_is_partial_and_claims_no_compliance():
    bus = _Object("BUS-MV", outserv=0, **{"m:Ikss": 8.0})
    bridge = _bridge(buses=[bus], command=_Command())

    result = short_circuit.run(bridge)

    assert result["status"] == "partial"
    assert result["violations"] == []
    assert result["validation_level"] == "fault_current_only_no_equipment_compliance"
    assert result["summary"]["interrupting_capacity_assessed"] is False
    assert any("no declara adecuación" in item for item in result["warnings"])


def test_short_circuit_missing_command_is_not_available():
    bridge = _bridge(buses=[_Object("BUS-MV")], missing=True)

    result = short_circuit.run(bridge)

    assert result["status"] == "not_available"
    assert result["ok"] is False
    assert result["command_used"] is None
    assert result["coverage"]["buses_with_ikss"] == 0
