"""Contrato del orquestador con una API PowerFactory simulada."""

from types import SimpleNamespace

import pytest

from flujos.bridge.powerfactory_bridge import PowerFactoryBridge, PowerFactoryError


class _Case:
    loc_name = "CASE-1"


class _App:
    def GetActiveStudyCase(self):
        return _Case()


def _bridge(monkeypatch):
    bridge = PowerFactoryBridge(show_gui=False)
    bridge._app = _App()
    monkeypatch.setattr(bridge, "reset_study_case", lambda: None)
    return bridge


def test_run_study_normalizes_legacy_success(monkeypatch):
    bridge = _bridge(monkeypatch)
    monkeypatch.setattr(bridge, "run_loadflow", lambda: {"ok": True, "records": []})
    result = bridge.run_study("load_flow")
    assert result["status"] == "success"
    assert result["scenario"] == "CASE-1"
    assert result["metadata"]["python_version"]


def test_run_study_converts_powerfactory_error(monkeypatch):
    bridge = _bridge(monkeypatch)

    def fail():
        raise PowerFactoryError("solver unavailable")

    monkeypatch.setattr(bridge, "run_loadflow", fail)
    result = bridge.run_study("load_flow")
    assert result["status"] == "failed"
    assert result["ok"] is False
    assert result["error_detail"]["detail"] == "solver unavailable"


def test_application_opening_targets_configured_user(monkeypatch):
    bridge = PowerFactoryBridge(show_gui=False)
    calls = []
    expected = object()
    pf = SimpleNamespace(GetApplicationExt=lambda user: calls.append(user) or expected)
    monkeypatch.setattr(
        "flujos.bridge.powerfactory_bridge.config.get_powerfactory_user",
        lambda: "Lenovo Legion",
    )
    app, label = bridge._request_application(pf)
    assert app is expected
    assert calls == ["Lenovo Legion"]
    assert label == "GetApplicationExt('Lenovo Legion')"


def test_application_opening_never_falls_back_after_missing_ext(monkeypatch):
    bridge = PowerFactoryBridge(show_gui=False)
    fallback_calls = []
    pf = SimpleNamespace(GetApplication=lambda: fallback_calls.append(True))
    monkeypatch.setattr(
        "flujos.bridge.powerfactory_bridge.config.get_powerfactory_user",
        lambda: "Lenovo Legion",
    )
    try:
        bridge._request_application(pf)
        assert False, "debe exigir GetApplicationExt para el usuario configurado"
    except PowerFactoryError as exc:
        assert "GetApplicationExt" in str(exc)
    assert fallback_calls == []


class _Command:
    def __init__(self, class_name="ComLdf"):
        self.class_name = class_name

    def GetClassName(self):
        return self.class_name

    def Execute(self):
        return 0


class _ReadOnlyCase:
    loc_name = "READ-ONLY"

    def __init__(self, contents=None, created=None):
        self.contents = list(contents or [])
        self.created = created
        self.create_calls = 0

    def GetContents(self, pattern, *_args):
        if "ComLdf" in pattern:
            return self.contents
        return []

    def CreateObject(self, _class_name, _name):
        self.create_calls += 1
        return self.created


class _CommandApp:
    def __init__(self, case, from_study_case=None):
        self.case = case
        self.from_study_case = from_study_case
        self.get_from_calls = 0

    def GetActiveStudyCase(self):
        return self.case

    def GetFromStudyCase(self, _class_name):
        self.get_from_calls += 1
        return self.from_study_case


def test_read_only_command_lookup_uses_existing_command_without_factory_call():
    command = _Command()
    case = _ReadOnlyCase([command])
    app = _CommandApp(case)
    bridge = PowerFactoryBridge(show_gui=False, allow_command_creation=False)
    bridge._app = app

    assert bridge._get_command("ComLdf") is command
    assert app.get_from_calls == 0
    assert case.create_calls == 0


def test_read_only_command_lookup_fails_without_creating_missing_command():
    case = _ReadOnlyCase()
    app = _CommandApp(case)
    bridge = PowerFactoryBridge(show_gui=False, allow_command_creation=False)
    bridge._app = app

    with pytest.raises(PowerFactoryError, match="allow_command_creation=False"):
        bridge._get_command("ComLdf")

    assert app.get_from_calls == 0
    assert case.create_calls == 0


def test_read_only_command_lookup_rejects_non_executable_object():
    non_command = type("Folder", (), {"GetClassName": lambda self: "ComLdf"})()
    case = _ReadOnlyCase([non_command])
    app = _CommandApp(case)
    bridge = PowerFactoryBridge(show_gui=False, allow_command_creation=False)
    bridge._app = app

    with pytest.raises(PowerFactoryError, match="no es un comando ejecutable"):
        bridge._get_command("ComLdf")

    assert app.get_from_calls == 0
    assert case.create_calls == 0


def test_default_mode_keeps_legacy_command_creation_fallback():
    non_command = type("Folder", (), {"GetClassName": lambda self: "IntFolder"})()
    created = _Command()
    case = _ReadOnlyCase(created=created)
    app = _CommandApp(case, from_study_case=non_command)
    bridge = PowerFactoryBridge(show_gui=False)
    bridge._app = app

    assert bridge._get_command("ComLdf") is created
    assert app.get_from_calls == 1
    assert case.create_calls == 1
