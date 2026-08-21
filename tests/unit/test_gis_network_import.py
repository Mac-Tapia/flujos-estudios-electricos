from __future__ import annotations

import json
from types import SimpleNamespace

import pandas as pd
import pytest

from flujos.geo.gis_network import (
    aggregate_loads_by_substation,
    build_network_from_gis_layers,
    create_aggregated_loads,
    set_pandapower_bus_geodata,
)


def test_unordered_loads_are_grouped_only_by_substation_id() -> None:
    rows = [
        {"id_subest": "SE03", "p_mw": 3, "q_mvar": 0.3},
        {"id_subest": "SE01", "p_mw": 1, "q_mvar": 0.1},
        {"id_subest": "SE02", "p_mw": 2, "q_mvar": 0.2},
        {"id_subest": "SE01", "p_mw": 4, "q_mvar": 0.4},
        {"id_subest": "SE03", "p_mw": 5, "q_mvar": 0.5},
    ]
    grouped = aggregate_loads_by_substation(rows)
    assert grouped["SE01"]["p_mw"] == 5
    assert grouped["SE03"]["p_mw"] == 8
    assert grouped["SE02"]["row_count"] == 1


def test_pandapower_modern_geo_column_receives_geojson() -> None:
    net = SimpleNamespace(bus=pd.DataFrame({"geo": [None]}))
    api = set_pandapower_bus_geodata(net, 0, longitude=-73.2, latitude=-3.7)
    assert api == "net.bus.geo"
    assert json.loads(net.bus.at[0, "geo"])["coordinates"] == [-73.2, -3.7]


def test_pandapower_legacy_bus_geodata_is_supported() -> None:
    net = SimpleNamespace(bus=pd.DataFrame(index=[0]), bus_geodata=pd.DataFrame(columns=["x", "y"]))
    api = set_pandapower_bus_geodata(net, 0, longitude=-73.2, latitude=-3.7)
    assert api == "net.bus_geodata"
    assert net.bus_geodata.loc[0, "x"] == -73.2


def test_unknown_substation_warns_and_is_not_created() -> None:
    calls = []
    pp = SimpleNamespace(create_load=lambda net, **kwargs: calls.append(kwargs) or 7)
    with pytest.warns(UserWarning, match=r"\[AVISO\]"):
        result = create_aggregated_loads(
            pp, object(), {"SE01": 1}, [{"id_subest": "SE99", "p_mw": 2, "q_mvar": 1}]
        )
    assert result["unknown_substations"] == ["SE99"]
    assert calls == []


def test_network_is_built_from_attribute_ids_not_row_order() -> None:
    substations = [
        {"id_subest": "SE02", "vn_kv": 22.9, "is_slack": False},
        {"id_subest": "SE01", "vn_kv": 22.9, "is_slack": True},
        {"id_subest": "SE03", "vn_kv": 22.9, "is_slack": False},
    ]
    loads = [
        {"id_subest": "SE03", "p_mw": 3, "q_mvar": 0.3},
        {"id_subest": "SE01", "p_mw": 1, "q_mvar": 0.1},
        {"id_subest": "SE03", "p_mw": 2, "q_mvar": 0.2},
    ]
    lines = [
        {
            "id_linea": "L2",
            "id_desde": "SE02",
            "id_hasta": "SE03",
            "length_km": 1,
            "r_ohm_per_km": 0.2,
            "x_ohm_per_km": 0.3,
            "max_i_ka": 0.4,
        },
        {
            "id_linea": "L1",
            "id_desde": "SE01",
            "id_hasta": "SE02",
            "length_km": 1,
            "r_ohm_per_km": 0.2,
            "x_ohm_per_km": 0.3,
            "max_i_ka": 0.4,
        },
    ]
    result = build_network_from_gis_layers(substations, loads, lines)
    model = result["model"]
    assert next(load for load in model.loads if load.bus == "SE03").p_mw == 5
    assert {(line.from_bus, line.to_bus) for line in model.lines} == {
        ("SE01", "SE02"),
        ("SE02", "SE03"),
    }
