"""Unit tests for P0 planning helpers (no PowerFactory required)."""

from __future__ import annotations

from flujos.studies._helpers import diagnose_ldf_failure, pf_attr
from flujos.studies.demand import collect_load_records
from flujos.studies.reliability import _indices_all_zero, _read_indices


class _FakeObj:
    def __init__(self, **attrs):
        self.__dict__.update(attrs)

    def GetAttribute(self, name):
        if name in self.__dict__:
            return self.__dict__[name]
        raise AttributeError(name)


def test_pf_attr_getattr_and_getattribute():
    obj = _FakeObj(**{"m:u": 1.02, "plini": 5.0})
    assert pf_attr(obj, "m:u") == 1.02
    assert pf_attr(obj, "missing", "plini") == 5.0
    assert pf_attr(obj, "nope") is None


def test_diagnose_ldf_long_horizon():
    d = diagnose_ldf_failure(
        execute_code=1,
        buses_with_u=0,
        n_buses=100,
        year="2030",
        pf_messages=["Load flow did not converge"],
        attempts=[{"execute_code": 1}, {"execute_code": 1}],
    )
    assert d["missing_model_data"] is True
    assert any("2030" in c for c in d["likely_causes"])
    assert any("no convergencia" in c.lower() or "converg" in c.lower() for c in d["likely_causes"])


def test_reliability_indices_helpers():
    obj = _FakeObj(**{"m:SAIDI": 0.0, "r:SAIFI": 1.5})
    idxs = _read_indices(obj)
    assert idxs["saidi"] == 0.0
    assert idxs["saifi"] == 1.5
    assert _indices_all_zero([{"saidi": 0, "saifi": 0}]) is True
    assert _indices_all_zero([{"saidi": 0, "saifi": 1.2}]) is False


def test_demand_collect_from_fake_bridge():
    class Cache:
        loads = [
            _FakeObj(loc_name="L1", plini=10.0, qlini=2.0, outserv=0, scale=1.05),
            _FakeObj(loc_name="L2", **{"m:P:bus1": 3.0, "m:Q:bus1": 0.5}),
        ]

    class App:
        def GetCalcRelevantObjects(self, _cls):
            return []

        def GetActiveStudyCase(self):
            return None

    class Bridge:
        app = App()
        cache = Cache()

        def refresh_network_cache(self):
            return self.cache

    records, summary = collect_load_records(Bridge())  # type: ignore[arg-type]
    assert len(records) == 2
    assert summary["n_loads"] == 2
    assert summary["data_complete"] is True
    assert summary["n_with_growth_attrs"] >= 1
