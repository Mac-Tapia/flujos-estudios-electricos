"""Unit tests for DigSILENT data import (sin PowerFactory)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from flujos.bridge.data_import import (
    ImportReport,
    has_pf_attribute,
    import_demand_loads,
    import_reliability_assets,
    read_table,
    resolve_object,
    set_pf_attribute,
    validate_columns,
    write_first_available,
)


class _FakeObj:
    def __init__(self, loc_name: str, cls: str = "ElmLne", **attrs):
        self.loc_name = loc_name
        self._cls = cls
        self.__dict__.update(attrs)
        self._attrs = set(attrs) | {"loc_name"}

    def GetClassName(self):
        return self._cls

    def GetFullName(self):
        return f"Network\\{self.loc_name}.{self._cls}"

    def HasAttribute(self, name: str) -> bool:
        return name in self._attrs or name in self.__dict__


class _FakeApp:
    def __init__(self, objects: list[_FakeObj]):
        self._objects = objects

    def GetCalcRelevantObjects(self, class_name: str):
        return [o for o in self._objects if o._cls == class_name]


class _FakeBridge:
    def __init__(self, objects: list[_FakeObj]):
        self.app = _FakeApp(objects)
        self.cache = type("C", (), {"loads": [], "lines": []})()

    def refresh_network_cache(self):
        return self.cache


TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "digsilent_data"


def test_read_and_validate_templates():
    assets = read_table(TEMPLATES / "reliability_assets.csv")
    validate_columns(assets, ("pf_name", "pf_class"), label="assets")
    assert len(assets) >= 2
    loads = read_table(TEMPLATES / "demand_loads.csv")
    validate_columns(loads, ("pf_name",), label="demand")


def test_validate_missing_columns():
    df = pd.DataFrame({"pf_name": ["A"]})
    with pytest.raises(ValueError, match="faltan columnas"):
        validate_columns(df, ("pf_name", "pf_class"), label="x")


def test_has_and_set_attribute():
    obj = _FakeObj("L1", nfail=0.0, mttr=0.0)
    assert has_pf_attribute(obj, "nfail")
    assert not has_pf_attribute(obj, "lam")
    ok, msg = set_pf_attribute(obj, "nfail", 0.15)
    assert ok, msg
    assert obj.nfail == 0.15


def test_write_first_available_dry_run_and_skip():
    obj = _FakeObj("L1", nfail=0.0)
    status, attr, _ = write_first_available(obj, ("nfail", "fout"), 0.2, dry_run=True)
    assert status == "written"
    assert attr == "nfail"
    assert obj.nfail == 0.0  # dry-run no escribe

    status2, attr2, msg = write_first_available(
        obj, ("lam", "fout"), 0.2, dry_run=False
    )
    assert status2 == "skipped"
    assert attr2 is None
    assert "ningún atributo" in msg


def test_write_first_available_real():
    obj = _FakeObj("L1", nfail=0.0, fout=0.0)
    status, attr, _ = write_first_available(obj, ("lam", "nfail"), 0.3, dry_run=False)
    assert status == "written"
    assert attr == "nfail"
    assert obj.nfail == 0.3


def test_resolve_object_and_import_assets(tmp_path: Path):
    line = _FakeObj("L-220-CHI-MOQ", "ElmLne", nfail=0.0, mttr=0.0)
    bridge = _FakeBridge([line])
    csv = tmp_path / "assets.csv"
    csv.write_text(
        "pf_name,pf_class,failure_rate,mttr_h,outage_duration_h,unavailability,write_target,notes\n"
        "L-220-CHI-MOQ,ElmLne,0.12,8,,,element,\n"
        "NO-EXISTE,ElmLne,0.1,1,,,element,\n",
        encoding="utf-8",
    )
    report = ImportReport(dry_run=False)
    import_reliability_assets(bridge, csv, dry_run=False, report=report)
    assert any(w["pf_name"] == "L-220-CHI-MOQ" for w in report.written)
    assert any(n["pf_name"] == "NO-EXISTE" for n in report.not_found)
    assert line.nfail == 0.12
    assert line.mttr == 8.0


def test_import_demand_dry_run(tmp_path: Path):
    load = _FakeObj("LOD-A", "ElmLod", plini=1.0, qlini=0.1, scale=1.0)
    bridge = _FakeBridge([load])
    csv = tmp_path / "demand.csv"
    csv.write_text(
        "pf_name,p_mw,q_mvar,scale,growth_factor,year,scenario,notes\n"
        "LOD-A,9.5,2.0,1.1,,,\n",
        encoding="utf-8",
    )
    report = ImportReport(dry_run=True)
    import_demand_loads(bridge, csv, dry_run=True, report=report)
    assert report.written
    assert load.plini == 1.0  # no escrito en dry-run


def test_resolve_ambiguous():
    a = _FakeObj("DUP", "ElmLne", nfail=0.0)
    b = _FakeObj("DUP", "ElmLne", nfail=0.0)
    app = _FakeApp([a, b])
    obj, msg = resolve_object(app, "DUP", "ElmLne")
    assert obj is None
    assert "ambiguo" in msg
