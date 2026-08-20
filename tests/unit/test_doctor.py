from __future__ import annotations

from flujos.utils import doctor
from flujos.utils.detection import PowerFactoryInstall


def test_doctor_reports_ready_local_environment(monkeypatch):
    install = PowerFactoryInstall(
        path=r"C:\Program Files\DIgSILENT\PowerFactory 2024",
        name="PowerFactory 2024",
        python_versions=[doctor.current_python_version_tag()],
    )
    monkeypatch.setattr(doctor, "find_installations", lambda: [install])
    report = doctor.run_doctor()
    assert report["ok"] is True
    assert report["failures"] == 0
    assert report["mode"] == "local"


def test_doctor_fails_when_powerfactory_is_missing(monkeypatch):
    monkeypatch.setattr(doctor, "find_installations", lambda: [])
    report = doctor.run_doctor()
    assert report["ok"] is False
    assert report["failures"] == 2
    failed = {item["name"] for item in report["checks"] if not item["ok"]}
    assert failed == {"powerfactory_installation", "powerfactory_bindings"}
