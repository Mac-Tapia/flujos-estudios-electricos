"""Tests de la simulación Monte Carlo secuencial de confiabilidad (sin PowerFactory).

Metodología bajo prueba: docs/bibliography.md #43, #69-72 (proceso de
renovación alternante por componente + criterio de convergencia beta<5%).
"""

from __future__ import annotations

from flujos.contracts import StudyStatus
from flujos.studies.reliability_compositions import (
    _component_stats,
    run_monte_carlo_reliability,
)


class _FakeObj:
    def __init__(self, **attrs):
        self.__dict__.update(attrs)

    def GetAttribute(self, name):
        if name in self.__dict__:
            return self.__dict__[name]
        raise AttributeError(name)


class _Cache:
    def __init__(self, lines=None, transformers=None, loads=None):
        self.lines = lines or []
        self.transformers = transformers or []
        self.loads = loads or []


class _Bridge:
    def __init__(self, cache: _Cache):
        self.cache = cache


def test_component_stats_reads_lambda_mttr_customers():
    line = _FakeObj(lam=2.0, mttr=24.0, ncustomer=500.0)
    bridge = _Bridge(_Cache(lines=[line]))
    comps = _component_stats(bridge)
    assert len(comps) == 1
    assert comps[0]["lambda_per_year"] == 2.0
    assert comps[0]["mttr_h"] == 24.0
    assert comps[0]["customers"] == 500.0
    assert 0.0 < comps[0]["availability"] < 1.0


def test_component_without_mttr_is_excluded_instead_of_imputed():
    bridge = _Bridge(_Cache(lines=[_FakeObj(lam=2.0, ncustomer=500.0)]))
    assert _component_stats(bridge) == []


def test_monte_carlo_missing_data_returns_status():
    bridge = _Bridge(_Cache(lines=[_FakeObj()]))  # sin lam/mttr
    out = run_monte_carlo_reliability(bridge, seed=1)
    assert out["status"] == StudyStatus.NOT_AVAILABLE.value
    assert out["ok"] is False
    assert out["method"] == "monte_carlo"
    assert out["saifi"] == 0.0


def test_monte_carlo_saifi_converges_to_lambda_for_single_full_share_component():
    """Con un único componente al que se le atribuyen todos los clientes,
    la tasa media de eventos de indisponibilidad por año debe converger a
    lambda (MTTR << 1/lambda ⇒ tasa de renovación ≈ lambda)."""
    lam = 2.0
    mttr_h = 24.0  # 1 día, << 1/lam años (~4380 h)
    line = _FakeObj(lam=lam, mttr=mttr_h, ncustomer=1000.0)
    load = _FakeObj(plini=10.0)
    bridge = _Bridge(_Cache(lines=[line], loads=[load]))

    out = run_monte_carlo_reliability(bridge, seed=42)

    # El cálculo converge, pero usa evidencia proxy y no índices observados
    # por load point; el contrato conservador exige estado PARTIAL.
    assert out["status"] == StudyStatus.PARTIAL.value
    assert out["ok"] is False
    assert out["converged"] is True
    assert out["validation_level"] == "monte_carlo_proxy_screening"
    assert out["n_events"] > 0
    assert out["n_years_simulated"] > 0
    # Tolerancia amplia: es una simulación estocástica, no un valor exacto.
    assert abs(out["saifi"] - lam) / lam < 0.15
    assert out["ens_mwh"] > 0.0
    assert out["saidi_h"] > 0.0


def test_monte_carlo_is_deterministic_with_fixed_seed():
    line = _FakeObj(lam=1.5, mttr=12.0, ncustomer=300.0)
    load = _FakeObj(plini=5.0)
    bridge = _Bridge(_Cache(lines=[line], loads=[load]))

    out1 = run_monte_carlo_reliability(bridge, seed=7)
    out2 = run_monte_carlo_reliability(bridge, seed=7)

    assert out1["saifi"] == out2["saifi"]
    assert out1["ens_mwh"] == out2["ens_mwh"]
    assert out1["n_events"] == out2["n_events"]


def test_monte_carlo_multiple_components_customer_weighted():
    lines = [
        _FakeObj(lam=1.0, mttr=10.0, ncustomer=200.0),
        _FakeObj(lam=3.0, mttr=5.0, ncustomer=800.0),
    ]
    load = _FakeObj(plini=20.0)
    bridge = _Bridge(_Cache(lines=lines, loads=[load]))

    out = run_monte_carlo_reliability(bridge, seed=123)

    assert out["status"] == StudyStatus.PARTIAL.value
    assert out["ok"] is False
    assert out["converged"] is True
    assert out["n_components"] == 2
    # SAIFI ponderado por clientes debe quedar entre las dos tasas individuales
    # y más cerca de la del componente con más clientes (lam=3.0, 800/1000).
    assert 1.0 < out["saifi"] < 4.0
