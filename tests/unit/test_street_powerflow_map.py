from __future__ import annotations

import networkx as nx

from flujos.geo.powerflow_map import loading_color, neutral_result_layers, voltage_color
from flujos.geo.street_routing import route_lines_on_graph
from flujos.solvers.base import BusResult, LineResult, PowerFlowResult


def test_lines_follow_shortest_street_route_by_electrical_ids() -> None:
    graph = nx.Graph()
    graph.add_node(1, x=-73.0, y=-3.0)
    graph.add_node(2, x=-73.1, y=-3.0)
    graph.add_node(3, x=-73.2, y=-3.0)
    graph.add_edge(1, 2, length=10)
    graph.add_edge(2, 3, length=10)
    result = route_lines_on_graph(
        graph, [{"id_linea": "L1", "id_desde": "SE01", "id_hasta": "SE02"}], {"SE01": 1, "SE02": 3}
    )
    assert result["routes"]["L1"]["path_nodes"] == [1, 2, 3]
    assert result["routes"]["L1"]["coordinates"][-1] == (-73.2, -3.0)


def test_map_colors_expose_voltage_and_loading_violations() -> None:
    assert voltage_color(0.94) == "#2563eb"
    assert voltage_color(1.06) == "#dc2626"
    assert loading_color(145) == "#dc2626"
    assert loading_color(85) == "#f59e0b"


def test_neutral_solver_results_are_mapped_by_asset_id() -> None:
    result = PowerFlowResult(
        "pandapower", True, (BusResult("SE01", 0.98, 0),), (LineResult("L1", 145),)
    )
    buses, lines = neutral_result_layers(result)
    assert buses["SE01"]["voltage_pu"] == 0.98
    assert lines["L1"]["loading_percent"] == 145
