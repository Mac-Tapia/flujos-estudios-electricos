"""Adaptador DGS ASCII V7 a contrato neutral de cálculo."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Mapping

from flujos.solvers.base import Bus, ExternalGrid, Line, Load, NetworkModel, Transformer

from .consolidator import ConsolidationError


def _number(value: Any, default: float | None = None) -> float:
    if value in (None, ""):
        if default is None:
            raise ValueError("valor ausente")
        return default
    return float(str(value).replace(",", "."))


def build_dgs_network_model(
    tables: Mapping[str, list[dict[str, Any]]], *, name: str
) -> NetworkModel:
    terms = {str(row["FID"]): row for row in tables.get("ElmTerm") or [] if row.get("FID")}
    types_line = {str(row["FID"]): row for row in tables.get("TypLne") or [] if row.get("FID")}
    types_tr = {str(row["FID"]): row for row in tables.get("TypTr2") or [] if row.get("FID")}
    endpoints: dict[str, list[str]] = defaultdict(list)
    for cubic in tables.get("StaCubic") or []:
        object_id, terminal = cubic.get("obj_id"), cubic.get("fold_id")
        if object_id and terminal in terms and str(terminal) not in endpoints[str(object_id)]:
            endpoints[str(object_id)].append(str(terminal))

    # Un acoplador cerrado representa continuidad eléctrica, no una línea con
    # impedancia artificial. Contraer sus terminales evita matrices numéricas
    # mal condicionadas y conserva abiertos los acopladores desconectados.
    parent = {identifier: identifier for identifier in terms}

    def find(identifier: str) -> str:
        while parent[identifier] != identifier:
            parent[identifier] = parent[parent[identifier]]
            identifier = parent[identifier]
        return identifier

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for row in tables.get("ElmCoup") or []:
        if str(row.get("on_off") or "1") != "1":
            continue
        connected = [terminal for terminal in endpoints.get(str(row.get("FID") or ""), [])]
        if len(connected) == 2:
            union(connected[0], connected[1])

    representative = {identifier: find(identifier) for identifier in terms}
    grouped_terms: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for identifier, row in terms.items():
        grouped_terms[representative[identifier]].append(row)
    buses = tuple(
        Bus(identifier, max(_number(row.get("uknom"), 0) for row in rows))
        for identifier, rows in grouped_terms.items()
        if max(_number(row.get("uknom"), 0) for row in rows) > 0
        and any(str(row.get("outserv") or "0") != "1" for row in rows)
    )
    active_bus_ids = {bus.id for bus in buses}

    def connected_buses(identifier: str) -> list[str]:
        return list(
            dict.fromkeys(
                representative[terminal]
                for terminal in endpoints.get(identifier, [])
                if terminal in representative and representative[terminal] in active_bus_ids
            )
        )

    lines: list[Line] = []
    skipped = []
    for row in tables.get("ElmLne") or []:
        if str(row.get("outserv") or "0") == "1":
            continue
        identifier = str(row.get("FID") or "")
        connected = connected_buses(identifier)
        type_row = types_line.get(str(row.get("typ_id") or ""))
        if len(connected) != 2 or type_row is None:
            skipped.append(identifier)
            continue
        lines.append(
            Line(
                identifier,
                connected[0],
                connected[1],
                _number(row.get("dline")),
                _number(type_row.get("rline")),
                _number(type_row.get("xline")),
                0.0,
                _number(type_row.get("InomAir"), _number(type_row.get("sline"), 0.1)),
            )
        )

    transformers = []
    for row in tables.get("ElmTr2") or []:
        if str(row.get("outserv") or "0") == "1":
            continue
        identifier = str(row.get("FID") or "")
        connected = connected_buses(identifier)
        type_row = types_tr.get(str(row.get("typ_id") or ""))
        if len(connected) != 2 or type_row is None:
            continue
        high, low = sorted(
            connected,
            key=lambda bus: next(item.nominal_kv for item in buses if item.id == bus),
            reverse=True,
        )
        transformers.append(
            Transformer(
                identifier,
                high,
                low,
                _number(type_row.get("strn")),
                _number(type_row.get("uktr")),
                max(
                    0.0,
                    _number(type_row.get("pcutr"), 0)
                    / max(_number(type_row.get("strn")), 1e-9)
                    / 10,
                ),
            )
        )

    loads = []
    for class_name in ("ElmLod", "ElmLodlv"):
        for row in tables.get(class_name) or []:
            identifier = str(row.get("FID") or "")
            connected = connected_buses(identifier)
            if len(connected) != 1:
                continue
            p = _number(row.get("plini"), 0) * _number(row.get("scale0"), 1)
            if class_name == "ElmLodlv":
                p /= 1000.0  # PowerFactory exporta plini de ElmLodlv en kW.
            if row.get("qlini") not in (None, ""):
                q = _number(row.get("qlini"))
                if class_name == "ElmLodlv":
                    q /= 1000.0
            else:
                cosphi = min(1.0, max(1e-6, _number(row.get("coslini"), 1)))
                q = (
                    abs(p)
                    * math.tan(math.acos(cosphi))
                    * (-1 if str(row.get("pf_recap") or "0") == "1" else 1)
                )
            loads.append(Load(identifier, connected[0], p, q))

    grids = []
    for row in tables.get("ElmXnet") or []:
        if str(row.get("outserv") or "0") == "1":
            continue
        identifier = str(row.get("FID") or "")
        connected = connected_buses(identifier)
        if len(connected) == 1:
            grids.append(ExternalGrid(connected[0], _number(row.get("usetp"), 1)))
    if not grids:
        raise ConsolidationError("DGS: no se encontró ElmXnet conectado mediante StaCubic")
    model = NetworkModel(
        name=name,
        buses=buses,
        lines=tuple(lines),
        transformers=tuple(transformers),
        loads=tuple(loads),
        generators=tuple(),
        external_grids=tuple({item.bus: item for item in grids}.values()),
        metadata={
            "source": "DGS V7",
            "type_completion": "fill_empty_only",
            "contracted_closed_couplers": str(
                sum(1 for key, value in representative.items() if key != value)
            ),
            "skipped_unconnected_lines": str(len(skipped)),
        },
    )
    model.validate()
    return model


def build_dgs_geojson(
    tables: Mapping[str, list[dict[str, Any]]],
    *,
    bus_results: Mapping[str, Mapping[str, Any]] | None = None,
    line_results: Mapping[str, Mapping[str, Any]] | None = None,
    normative: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Construye el plano georreferenciado DGS sin alterar sus coordenadas."""
    terms = {str(row["FID"]): row for row in tables.get("ElmTerm") or [] if row.get("FID")}
    endpoints: dict[str, list[str]] = defaultdict(list)
    for cubic in tables.get("StaCubic") or []:
        object_id, terminal = cubic.get("obj_id"), str(cubic.get("fold_id") or "")
        if object_id and terminal in terms and terminal not in endpoints[str(object_id)]:
            endpoints[str(object_id)].append(terminal)
    parent = {identifier: identifier for identifier in terms}

    def find(identifier: str) -> str:
        while parent[identifier] != identifier:
            parent[identifier] = parent[parent[identifier]]
            identifier = parent[identifier]
        return identifier

    for row in tables.get("ElmCoup") or []:
        if str(row.get("on_off") or "1") != "1":
            continue
        connected = endpoints.get(str(row.get("FID") or ""), [])
        if len(connected) == 2:
            left, right = find(connected[0]), find(connected[1])
            if left != right:
                parent[right] = left
    representative = {identifier: find(identifier) for identifier in terms}
    coordinates: dict[str, tuple[float, float]] = {}
    for identifier, row in terms.items():
        try:
            latitude, longitude = _number(row.get("GPSlat")), _number(row.get("GPSlon"))
        except ValueError:
            continue
        if (latitude == 0 and longitude == 0) or not (
            -90 <= latitude <= 90 and -180 <= longitude <= 180
        ):
            continue
        coordinates.setdefault(representative[identifier], (longitude, latitude))
    matrix_values: dict[str, dict[int, dict[int, float]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    for item in tables.get("Matrix") or []:
        try:
            matrix_values[str(item["FID"])][int(item["MatRow"])][
                int(item["MatColumn"])
            ] = _number(item.get("Val"))
        except (KeyError, TypeError, ValueError):
            continue

    features: list[dict[str, Any]] = []
    voltage_min = float((normative or {}).get("voltage_min_pu", 0.95))
    voltage_max = float((normative or {}).get("voltage_max_pu", 1.05))
    loading_max = float((normative or {}).get("loading_max_percent", 100.0))
    for identifier, (longitude, latitude) in coordinates.items():
        source = terms.get(identifier, {})
        result = (bus_results or {}).get(identifier, {})
        voltage = result.get("voltage_pu")
        if not isinstance(voltage, (int, float)) or not math.isfinite(float(voltage)):
            compliance = "no_result"
        elif float(voltage) < voltage_min or float(voltage) > voltage_max:
            compliance = "violation"
        elif float(voltage) < voltage_min + 0.01 or float(voltage) > voltage_max - 0.01:
            compliance = "preventive"
        else:
            compliance = "compliant"
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [longitude, latitude]},
                "properties": {
                    "id": identifier,
                    "name": source.get("loc_name") or identifier,
                    "element_type": "bus",
                    "nominal_kv": _number(source.get("uknom"), 0),
                    "voltage_pu": voltage,
                    "angle_deg": result.get("angle_deg"),
                    "compliance_status": compliance,
                    "norm_voltage_min_pu": voltage_min,
                    "norm_voltage_max_pu": voltage_max,
                    "norm_profile": (normative or {}).get("profile"),
                    "operational_state": (normative or {}).get("operational_state", "normal"),
                },
            }
        )
    # La geometría es una representación del mismo objeto eléctrico, no una
    # línea sustituta: transformadores y convertidores conservan su clase para
    # que el unifilar dibuje el símbolo correspondiente sobre sus terminales.
    for class_name, element_type in (
        ("ElmLne", "line"),
        ("ElmTr2", "transformer"),
        ("ElmTr3", "transformer_3w"),
        ("ElmTr4", "transformer_4w"),
        ("ElmVsc", "converter"),
    ):
        for row in tables.get(class_name) or []:
            identifier = str(row.get("FID") or "")
            connected = list(
                dict.fromkeys(
                    representative[item]
                    for item in endpoints.get(identifier, [])
                    if item in representative and representative[item] in coordinates
                )
            )
            expected_terminals = {"ElmTr3": 3, "ElmTr4": 4}.get(class_name, 2)
            if len(connected) != expected_terminals:
                continue
            result = (line_results or {}).get(identifier, {})
            loading = result.get("loading_percent")
            if not isinstance(loading, (int, float)) or not math.isfinite(float(loading)):
                compliance = "no_result"
            elif float(loading) > loading_max:
                compliance = "violation"
            elif float(loading) > 0.8 * loading_max:
                compliance = "preventive"
            else:
                compliance = "compliant"
            route_coordinates = [list(coordinates[terminal]) for terminal in connected]
            geometry_source = "electrical_endpoints"
            matrix_id = str(row.get("GPScoords:MATRIX") or "")
            matrix_route = [
                [columns[1], columns[0]]
                for _, columns in sorted(matrix_values.get(matrix_id, {}).items())
                if 0 in columns and 1 in columns
            ]
            if class_name == "ElmLne" and len(matrix_route) >= 2:
                start, end = route_coordinates
                direct = (matrix_route[0][0] - start[0]) ** 2 + (
                    matrix_route[0][1] - start[1]
                ) ** 2
                reverse = (matrix_route[-1][0] - start[0]) ** 2 + (
                    matrix_route[-1][1] - start[1]
                ) ** 2
                if reverse < direct:
                    matrix_route.reverse()
                route_coordinates = [start, *matrix_route, end]
                geometry_source = "DGS_GPScoords_MATRIX"
            features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": route_coordinates,
                    },
                    "properties": {
                        "id": identifier,
                        "name": row.get("loc_name") or identifier,
                        "element_type": element_type,
                        "from_bus": connected[0],
                        "to_bus": connected[1],
                        "third_bus": connected[2] if len(connected) == 3 else None,
                        "source_class": class_name,
                        "winding_count": expected_terminals if class_name.startswith("ElmTr") else None,
                        "compensation_winding": bool(
                            class_name in {"ElmTr3", "ElmTr4"}
                            and str(row.get("compensation_winding") or row.get("is_compensation") or "0") == "1"
                        ),
                        "loading_percent": loading,
                        "compliance_status": compliance,
                        "norm_loading_max_percent": loading_max,
                        "norm_profile": (normative or {}).get("profile"),
                        "operational_state": (normative or {}).get(
                            "operational_state", "normal"
                        ),
                        "geometry_source": geometry_source,
                        "routing_status": "dgs_georeferenced_route"
                        if geometry_source == "DGS_GPScoords_MATRIX"
                        else "pending_route",
                    },
                }
            )
    return {"type": "FeatureCollection", "features": features}
