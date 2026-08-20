"""Pruebas del guard transaccional sin abrir PowerFactory."""

from __future__ import annotations

import pytest

from flujos.bridge.powerfactory_bridge import NetworkCache, PowerFactoryBridge
from flujos.bridge.state_guard import (
    PowerFactoryStateGuard,
    StateCaptureError,
    StateRestorationError,
)


class _FakeObject:
    def __init__(self, name: str, **attributes):
        object.__setattr__(self, "loc_name", name)
        object.__setattr__(self, "_blocked", set())
        for attribute, value in attributes.items():
            object.__setattr__(self, attribute, value)

    def GetClassName(self):
        return "FakeElm"

    def SetAttribute(self, attribute, value):
        if attribute in self._blocked:
            raise RuntimeError(f"blocked {attribute}")
        object.__setattr__(self, attribute, value)
        return 0

    def __setattr__(self, attribute, value):
        if attribute in self._blocked:
            raise RuntimeError(f"blocked {attribute}")
        object.__setattr__(self, attribute, value)


class _ApiOnlyObject:
    loc_name = "API-ONLY"

    def __init__(self):
        self.values = {"outserv": 0}

    def HasAttribute(self, attribute):
        return attribute in self.values

    def GetAttribute(self, attribute):
        return self.values[attribute]

    def SetAttribute(self, attribute, value):
        self.values[attribute] = value


def test_guard_restores_changes_and_skips_missing_attributes():
    load = _FakeObject("LOAD-1", outserv=0, plini=3.5, qlini=1.2)
    groups = {"loads": [load]}

    with PowerFactoryStateGuard(groups) as guard:
        load.outserv = 1
        load.plini = 9.0

    assert load.outserv == 0
    assert load.plini == 3.5
    assert load.qlini == 1.2
    assert guard.report.ok is True
    assert guard.report.attributes_captured == 3
    assert guard.report.attributes_restored == 2
    assert guard.report.attributes_unchanged == 1
    assert guard.report.attributes_missing == 4  # scale/scale0/pscale/qscale
    assert guard.report.to_dict()["restoration_complete"] is True


def test_guard_restores_before_propagating_body_exception():
    line = _FakeObject("LINE-1", outserv=0)
    guard = PowerFactoryStateGuard({"lines": [line]})

    with pytest.raises(ValueError, match="fallo del estudio"):
        with guard:
            line.outserv = 1
            raise ValueError("fallo del estudio")

    assert line.outserv == 0
    assert guard.report.ok is True


def test_restore_is_best_effort_and_reports_each_unrestored_attribute():
    failing = _FakeObject("FAIL", outserv=0)
    healthy = _FakeObject("OK", outserv=0)
    guard = PowerFactoryStateGuard({"lines": [failing, healthy]})

    guard.capture()
    failing.outserv = 1
    healthy.outserv = 1
    failing._blocked.add("outserv")
    report = guard.restore()

    assert failing.outserv == 1
    assert healthy.outserv == 0
    assert report.ok is False
    assert report.restoration_complete is False
    assert report.attributes_restored == 1
    assert len(report.restore_errors) == 1
    assert report.restore_errors[0].object_name == "FAIL"
    assert report.restore_errors[0].attribute == "outserv"


def test_strict_mode_raises_after_best_effort_restore():
    line = _FakeObject("LINE-1", outserv=0)

    with pytest.raises(StateRestorationError) as raised:
        with PowerFactoryStateGuard({"lines": [line]}, strict=True):
            line.outserv = 1
            line._blocked.add("outserv")

    assert raised.value.report.restore_errors


def test_guard_supports_getattribute_only_wrappers():
    line = _ApiOnlyObject()

    with PowerFactoryStateGuard({"lines": [line]}) as guard:
        line.values["outserv"] = 1

    assert line.values["outserv"] == 0
    assert guard.report.ok is True


class _UnreadableObject:
    loc_name = "UNREADABLE"

    def HasAttribute(self, attribute):
        return attribute == "outserv"

    def __getattribute__(self, attribute):
        if attribute == "outserv":
            raise RuntimeError("direct read failed")
        return object.__getattribute__(self, attribute)

    def GetAttribute(self, _attribute):
        raise RuntimeError("API read failed")


def test_strict_mode_stops_before_body_when_capture_is_incomplete():
    body_executed = False
    guard = PowerFactoryStateGuard({"lines": [_UnreadableObject()]}, strict=True)

    with pytest.raises(StateCaptureError) as raised:
        with guard:
            body_executed = True

    assert body_executed is False
    assert raised.value.report.capture_errors[0].attribute == "outserv"


class _FakeCase:
    def __init__(self, ldf, shc):
        self.ldf = ldf
        self.shc = shc
        self.patterns = []

    def GetContents(self, pattern, *_args):
        self.patterns.append(pattern)
        if pattern in ("*.ComLdf", "ComLdf"):
            return [self.ldf]
        if pattern in ("*.ComShc", "ComShc"):
            return [self.shc]
        return []


class _FakeApp:
    def __init__(self, case):
        self.case = case

    def GetActiveStudyCase(self):
        return self.case


def test_bridge_guard_includes_existing_commands_without_creating_objects():
    load = _FakeObject("LOAD-1", plini=4.0)
    ldf = _FakeObject("LDF", iopt_net=0)
    shc = _FakeObject("SHC", iopt_mde=0)
    case = _FakeCase(ldf, shc)
    bridge = PowerFactoryBridge(show_gui=False)
    bridge._app = _FakeApp(case)
    bridge._cache = NetworkCache(loads=[load], populated=True)

    with bridge.preserve_operational_state() as guard:
        load.plini = 8.0
        ldf.iopt_net = 2
        shc.iopt_mde = 1

    assert (load.plini, ldf.iopt_net, shc.iopt_mde) == (4.0, 0, 0)
    assert guard.report.ok is True
    assert "*.ComLdf" in case.patterns
    assert "*.ComShc" in case.patterns
