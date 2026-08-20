"""Escalado de carga (scale/scale0) en la lectura de potencia de ElmLod.

Cierra el hallazgo abierto en docs/bibliography.md: `plini` es el setpoint
nominal de la carga, no la potencia entregada. La fórmula oficial de DIgSILENT
(TechRef General Load) es P = scale · P0 con P0 = plini, y el resultado
post-flujo (m:P) ya incorpora ese factor. Estos tests fijan esa semántica en
los cuatro consumidores: helpers, demanda, siting y estabilidad de tensión.

No requieren PowerFactory: son objetos sintéticos que reproducen los dos
estados posibles del modelo (con resultado LDF y sin él).
"""

from __future__ import annotations

from flujos.studies._helpers import (
    load_active_power_mw,
    load_effective_pq,
    load_scale_factor,
    system_load_mw,
)
from flujos.studies.demand import collect_load_records
from flujos.studies.substation_siting import _loads_from_pf


class _FakeObj:
    def __init__(self, **attrs):
        self.__dict__.update(attrs)

    def GetAttribute(self, name):
        if name in self.__dict__:
            return self.__dict__[name]
        raise AttributeError(name)


class _Bridge:
    def __init__(self, loads):
        self.cache = _FakeObj(loads=loads, buses=[], lines=[])
        self.app = _FakeObj()

    def refresh_network_cache(self):
        return self.cache


# --- helpers ---------------------------------------------------------------


def test_measured_result_wins_over_setpoint():
    """Si hay resultado de flujo (m:P), es la potencia real: se usa tal cual
    y NO se vuelve a multiplicar por scale (ya lo incorpora)."""
    load = _FakeObj(plini=10.0, scale=2.0, **{"m:P:bus1": 7.5})
    assert load_active_power_mw(load) == 7.5


def test_setpoint_fallback_applies_scale():
    """Sin resultado LDF: P = scale · plini (no plini crudo)."""
    load = _FakeObj(plini=10.0, scale=1.05)
    assert load_active_power_mw(load) == 10.5


def test_scale0_used_when_scale_absent():
    load = _FakeObj(plini=4.0, scale0=0.5)
    assert load_scale_factor(load) == 0.5
    assert load_active_power_mw(load) == 2.0


def test_scale_defaults_to_one_when_absent():
    load = _FakeObj(plini=8.0)
    assert load_scale_factor(load) == 1.0
    assert load_active_power_mw(load) == 8.0


def test_no_power_data_returns_none():
    assert load_active_power_mw(_FakeObj(loc_name="vacio")) is None


def test_effective_pq_preserves_sign_and_scales_reactive():
    """load_effective_pq conserva el signo (a diferencia de la magnitud
    load_active_power_mw) y aplica el mismo scale a Q0 = qlini."""
    load = _FakeObj(plini=-10.0, qlini=2.0, scale=1.5)
    p, q = load_effective_pq(load)
    assert p == -15.0
    assert q == 3.0
    assert load_active_power_mw(load) == 15.0


def test_system_load_sums_effective_power():
    bridge = _Bridge(
        [
            _FakeObj(plini=10.0, scale=1.2),  # 12.0 por setpoint·scale
            _FakeObj(plini=99.0, scale=3.0, **{"m:P:bus1": 4.0}),  # 4.0 medido
        ]
    )
    assert system_load_mw(bridge) == 16.0


# --- demanda ---------------------------------------------------------------


def test_demand_reports_effective_and_nominal_separately():
    """p_mw es efectivo (plini·scale); p_set_mw sigue siendo el nominal."""
    bridge = _Bridge([_FakeObj(loc_name="L1", plini=10.0, qlini=2.0, scale=1.05)])
    records, summary = collect_load_records(bridge)  # type: ignore[arg-type]

    rec = records[0]
    assert rec["p_mw"] == 10.5
    assert rec["q_mvar"] == 2.1
    assert rec["p_set_mw"] == 10.0  # nominal sin escalar, sin cambio
    assert rec["q_set_mvar"] == 2.0
    assert rec["scale"] == 1.05
    assert summary["p_total_mw"] == 10.5


def test_demand_total_matches_system_load_mw():
    """Regresión: demand.p_total_mw y _helpers.system_load_mw (usado por
    voltage_stability y confiabilidad) deben coincidir para el mismo modelo."""
    loads = [
        _FakeObj(loc_name="L1", plini=10.0, scale=1.05),
        _FakeObj(loc_name="L2", **{"m:P:bus1": 3.0}),
    ]
    bridge = _Bridge(loads)
    _, summary = collect_load_records(bridge)  # type: ignore[arg-type]
    assert summary["p_total_mw"] == system_load_mw(bridge)


# --- siting ----------------------------------------------------------------


def test_siting_weights_use_effective_power():
    """El peso de densidad w_i = P_i debe reflejar el escalado: con scale=2 la
    carga pesa el doble en el centroide ponderado de Lloyd/PSO."""
    loads = [
        _FakeObj(loc_name="A", GPSlat=-3.75, GPSlon=-73.25, plini=5.0, scale=2.0),
        _FakeObj(loc_name="B", GPSlat=-3.80, GPSlon=-73.30, plini=5.0),
    ]
    points = {p["name"]: p for p in _loads_from_pf(_Bridge(loads))}

    assert points["A"]["p_mw"] == 10.0
    assert points["B"]["p_mw"] == 5.0


def test_siting_prefers_ldf_result_over_setpoint():
    loads = [
        _FakeObj(
            loc_name="A",
            GPSlat=-3.75,
            GPSlon=-73.25,
            plini=5.0,
            scale=2.0,
            **{"m:P:bus1": 6.0},
        )
    ]
    points = _loads_from_pf(_Bridge(loads))
    assert points[0]["p_mw"] == 6.0
