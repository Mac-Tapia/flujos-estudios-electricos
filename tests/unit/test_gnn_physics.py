"""Validación de precisión del componente físico (PINN) del módulo GNN.

Metodología (docs/bibliography.md #44, #49-56, #59): las ecuaciones de
flujo de potencia AC en forma polar (`power_flow_residual`) se contrastan
contra la formulación equivalente en fasores complejos S=V·conj(Y·V) — dos
caminos de cálculo matemáticamente independientes. Si coinciden, la
implementación es correcta (no es una tautología: son dos fórmulas
distintas del mismo fenómeno físico).
"""

from __future__ import annotations

import numpy as np

from flujos.decision_layer.gnn import (
    build_network_graph,
    extract_topology_from_bridge,
    physics_loss,
    power_flow_residual,
    run_gnn_agent,
    ybus_from_lines,
)


def _complex_power_injection(v: np.ndarray, theta: np.ndarray, y_complex: np.ndarray) -> np.ndarray:
    """S = V * conj(Y @ V) — formulación fasorial directa (Ohm + potencia
    compleja), independiente de la forma polar G/B usada en power_flow_residual."""
    v_phasor = v * np.exp(1j * theta)
    i_inj = y_complex @ v_phasor
    s_inj = v_phasor * np.conj(i_inj)
    return s_inj


def test_ybus_matches_manual_two_bus_admittance():
    """Y-bus de una línea 1<->2 con r=0.02, x=0.10 pu debe coincidir con el
    cálculo manual de Y=1/(r+jx)."""
    g, b = ybus_from_lines(2, [{"from": 0, "to": 1, "r_pu": 0.02, "x_pu": 0.10}])
    y = 1.0 / (0.02 + 1j * 0.10)
    assert abs(g[0, 0] - y.real) < 1e-9
    assert abs(b[0, 0] - y.imag) < 1e-9
    assert abs(g[0, 1] - (-y.real)) < 1e-9
    assert abs(b[0, 1] - (-y.imag)) < 1e-9
    # Simetría y balance de fila (sin shunt: cada fila suma ~0)
    assert np.allclose(g, g.T)
    assert np.allclose(b, b.T)
    assert abs(g[0].sum()) < 1e-9
    assert abs(b[0].sum()) < 1e-9


def test_ybus_skips_incomplete_impedance_instead_of_assuming_zero_component():
    g, b = ybus_from_lines(2, [{"from": 0, "to": 1, "x_pu": 0.1}])
    assert np.count_nonzero(g) == 0
    assert np.count_nonzero(b) == 0


def test_power_flow_residual_zero_for_self_consistent_two_bus_state():
    """Si P_inj/Q_inj se calculan EXACTAMENTE con las mismas ecuaciones
    (V, theta arbitrarios), el residuo debe ser cero (consistencia interna)."""
    g, b = ybus_from_lines(2, [{"from": 0, "to": 1, "r_pu": 0.02, "x_pu": 0.10}])
    v = np.array([1.0, 0.97])
    theta = np.array([0.0, -0.05])

    dtheta = theta[:, None] - theta[None, :]
    vv = v[:, None] * v[None, :]
    p_true = np.sum(vv * (g * np.cos(dtheta) + b * np.sin(dtheta)), axis=1)
    q_true = np.sum(vv * (g * np.sin(dtheta) - b * np.cos(dtheta)), axis=1)

    dp, dq = power_flow_residual(v, theta, p_true, q_true, g, b)
    assert np.allclose(dp, 0.0, atol=1e-10)
    assert np.allclose(dq, 0.0, atol=1e-10)
    assert physics_loss(v, theta, p_true, q_true, g, b) < 1e-18


def test_power_flow_residual_matches_independent_complex_phasor_formulation():
    """Validación cruzada real: la forma polar G/B (power_flow_residual) debe
    coincidir con S=V·conj(Y·V) calculado de forma totalmente independiente
    (fasores complejos), para un sistema de 3 barras con líneas arbitrarias."""
    n = 3
    lines = [
        {"from": 0, "to": 1, "r_pu": 0.01, "x_pu": 0.08},
        {"from": 1, "to": 2, "r_pu": 0.015, "x_pu": 0.09},
        {"from": 0, "to": 2, "r_pu": 0.02, "x_pu": 0.12},
    ]
    g, b = ybus_from_lines(n, lines)
    y_complex = g + 1j * b

    rng = np.random.default_rng(42)
    v = 1.0 + rng.uniform(-0.05, 0.05, size=n)
    theta = rng.uniform(-0.1, 0.1, size=n)
    theta[0] = 0.0  # barra slack como referencia angular

    s_phasor = _complex_power_injection(v, theta, y_complex)
    p_inj, q_inj = s_phasor.real, s_phasor.imag

    dp, dq = power_flow_residual(v, theta, p_inj, q_inj, g, b)

    assert np.allclose(dp, 0.0, atol=1e-9), f"mismatch P entre formulaciones: {dp}"
    assert np.allclose(dq, 0.0, atol=1e-9), f"mismatch Q entre formulaciones: {dq}"


def test_power_flow_residual_detects_inconsistent_state():
    """Un estado (V, theta) que NO corresponde a p_inj/q_inj dados debe
    producir un residuo apreciablemente distinto de cero (el chequeo de
    consistencia física debe poder fallar, no siempre dar 0)."""
    g, b = ybus_from_lines(2, [{"from": 0, "to": 1, "r_pu": 0.02, "x_pu": 0.10}])
    v = np.array([1.0, 0.97])
    theta = np.array([0.0, -0.05])
    # Inyecciones incorrectas a propósito (no las que ese V/theta implica)
    p_wrong = np.array([5.0, -5.0])
    q_wrong = np.array([2.0, -2.0])

    dp, dq = power_flow_residual(v, theta, p_wrong, q_wrong, g, b)
    assert np.max(np.abs(dp)) > 0.5
    assert physics_loss(v, theta, p_wrong, q_wrong, g, b) > 0.1


# ------------------------------------------------------- extract_topology_from_bridge


class _FakeObj:
    def __init__(self, *, units=None, descriptions=None, **attrs):
        self.__dict__.update(attrs)
        self._units = units or {}
        self._descriptions = descriptions or {}

    def GetAttribute(self, name):
        if name in self.__dict__:
            return self.__dict__[name]
        raise AttributeError(name)

    def GetAttributeUnit(self, name):
        return self._units.get(name, "")

    def GetAttributeDescription(self, name, short=0):
        return self._descriptions.get(name, name)

    def GetFullName(self):
        return self.__dict__.get("full_name", self.__dict__.get("loc_name", "unknown"))


class _Cache:
    def __init__(self, buses, lines):
        self.buses = buses
        self.lines = lines


class _Bridge:
    def __init__(self, cache):
        self.cache = cache


def test_extract_topology_from_bridge_with_direct_calculated_impedance():
    bus1 = _FakeObj(loc_name="B1", uknom=10.0, units={"uknom": "kV"})
    bus2 = _FakeObj(loc_name="B2", uknom=10.0, units={"uknom": "kV"})
    cubicle1 = _FakeObj(cterm=bus1)
    cubicle2 = _FakeObj(cterm=bus2)
    line = _FakeObj(
        loc_name="L1",
        units={"c:R1": "Ohm", "c:X1": "Ohm"},
        **{"bus1": cubicle1, "bus2": cubicle2, "c:R1": 0.02, "c:X1": 0.10},
    )
    bridge = _Bridge(_Cache(buses=[bus1, bus2], lines=[line]))

    topo = extract_topology_from_bridge(bridge, system_base_mva=10.0)
    assert topo["status"] == "complete"
    assert len(topo["nodes"]) == 2
    assert len(topo["lines"]) == 1
    assert topo["lines"][0]["r_ohm"] == 0.02
    assert topo["lines"][0]["x_ohm"] == 0.10
    assert topo["lines"][0]["r_pu"] == 0.002
    assert topo["lines"][0]["x_pu"] == 0.01
    assert topo["lines"][0]["provenance"]["resistance"]["reported_unit"] == "Ohm"
    assert topo["coverage"]["impedance_coverage_ratio"] == 1.0


def test_extract_topology_from_bridge_keeps_edge_but_reports_missing_impedance():
    """Si no se encuentra ningún atributo de impedancia conocido, la línea
    se omite (no se inventa un valor) — comportamiento defensivo esperado."""
    bus1 = _FakeObj(loc_name="B1", uknom=10.0, units={"uknom": "kV"})
    bus2 = _FakeObj(loc_name="B2", uknom=10.0, units={"uknom": "kV"})
    line = _FakeObj(loc_name="L1", bus1=bus1, bus2=bus2)  # sin R/X ni typ_id
    bridge = _Bridge(_Cache(buses=[bus1, bus2], lines=[line]))

    topo = extract_topology_from_bridge(bridge)
    assert topo["status"] == "partial"
    assert len(topo["lines"]) == 1
    assert topo["lines"][0]["impedance_status"] == "partial"
    assert len(topo["edges"]) == 1
    assert topo["coverage"]["lines_with_impedance"] == 0
    assert topo["parameter_issues"][0]["reason"] == "impedance_unavailable"


def test_extract_topology_does_not_assume_units_when_api_does_not_report_them():
    bus1 = _FakeObj(loc_name="B1", uknom=10.0, units={"uknom": "kV"})
    bus2 = _FakeObj(loc_name="B2", uknom=10.0, units={"uknom": "kV"})
    line = _FakeObj(
        loc_name="L1",
        bus1=bus1,
        bus2=bus2,
        **{"c:R1": 0.02, "c:X1": 0.10},
    )
    topo = extract_topology_from_bridge(_Bridge(_Cache([bus1, bus2], [line])))
    assert topo["status"] == "partial"
    assert "r_pu" not in topo["lines"][0]
    assert "r_ohm" not in topo["lines"][0]
    assert "direct_impedance_unit_missing_or_incompatible" in topo["parameter_issues"][0][
        "issues"
    ]


def test_extract_topology_from_bridge_no_buses_returns_partial_report():
    bridge = _Bridge(_Cache(buses=[], lines=[]))
    topology = extract_topology_from_bridge(bridge)
    assert topology["status"] == "partial"
    assert topology["coverage"]["buses_total"] == 0


def test_build_network_graph_uses_exported_node_ids_and_line_edges():
    topology = {
        "nodes": [
            {"id": "GRID/B1", "attributes": {"nominal_voltage": {"value": 10.0}}},
            {"id": "GRID/B2", "attributes": {"nominal_voltage": {"value": 10.0}}},
        ],
        "lines": [{"from": 0, "to": 1}],
    }
    graph = build_network_graph(topology)
    assert graph.node_ids == ["GRID/B1", "GRID/B2"]
    assert graph.edges == [(0, 1)]
    assert graph.features.tolist() == [[10.0, 1.0], [10.0, 1.0]]


# ------------------------------------------------------- run_gnn_agent(physics_state=)


def test_run_gnn_agent_reports_consistent_physics_state():
    g, b = ybus_from_lines(2, [{"from": 0, "to": 1, "r_pu": 0.02, "x_pu": 0.10}])
    v = np.array([1.0, 0.97])
    theta = np.array([0.0, -0.05])
    dtheta = theta[:, None] - theta[None, :]
    vv = v[:, None] * v[None, :]
    p_true = np.sum(vv * (g * np.cos(dtheta) + b * np.sin(dtheta)), axis=1)
    q_true = np.sum(vv * (g * np.sin(dtheta) - b * np.cos(dtheta)), axis=1)

    out = run_gnn_agent(
        physics_state={"v": v, "theta": theta, "p_inj": p_true, "q_inj": q_true, "g": g, "b": b}
    )
    assert out["physics_consistency"]["consistent"] is True
    assert out["physics_consistency"]["physics_loss"] < 1e-12


def test_run_gnn_agent_reports_inconsistent_physics_state():
    g, b = ybus_from_lines(2, [{"from": 0, "to": 1, "r_pu": 0.02, "x_pu": 0.10}])
    v = np.array([1.0, 0.97])
    theta = np.array([0.0, -0.05])
    out = run_gnn_agent(
        physics_state={
            "v": v,
            "theta": theta,
            "p_inj": np.array([5.0, -5.0]),
            "q_inj": np.array([2.0, -2.0]),
            "g": g,
            "b": b,
        }
    )
    assert out["physics_consistency"]["consistent"] is False
    assert out["physics_consistency"]["max_p_mismatch_pu"] > 0.5


def test_run_gnn_agent_without_physics_state_has_no_consistency_key():
    out = run_gnn_agent(topology={"nodes": ["a", "b"], "edges": [["a", "b"]]})
    assert "physics_consistency" not in out


def test_untrained_message_passing_is_deterministic():
    topology = {
        "nodes": [{"id": "a", "feature": 0.2}, {"id": "b", "feature": 0.8}],
        "edges": [["a", "b"]],
    }
    first = run_gnn_agent(topology=topology, steps=3)
    second = run_gnn_agent(topology=topology, steps=3)
    assert first["backend"] == second["backend"]
    assert first["utilities"] == second["utilities"]


def test_topology_nodes_do_not_turn_missing_criteria_into_zero_costs():
    out = run_gnn_agent(
        topology={"nodes": ["B1", "B2"], "edges": [["B1", "B2"]]},
        scenario_scores={"S": {"load_flow": 1.0, "reliability": 3.0}},
    )
    assert out["utilities"]["S"] == 1.0 / 3.0
