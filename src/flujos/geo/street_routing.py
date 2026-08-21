"""Ruteo de líneas eléctricas sobre calles reales de OpenStreetMap."""

from __future__ import annotations

from typing import Any, Iterable, Mapping


def download_street_graph(
    *, place: str | None = None, polygon: Any = None, network_type: str = "drive"
) -> Any:
    """Descarga explícita; no se invoca durante importación ni pruebas."""
    try:
        import osmnx as ox
    except ImportError as exc:
        raise RuntimeError("Instale el extra GIS: pip install -e '.[gis]'") from exc
    if polygon is not None:
        return ox.graph_from_polygon(polygon, network_type=network_type, simplify=True)
    if place:
        return ox.graph_from_place(place, network_type=network_type, simplify=True)
    raise ValueError("Debe indicar place o polygon")


def nearest_street_nodes(graph: Any, points: Mapping[str, Mapping[str, float]]) -> dict[str, Any]:
    try:
        import osmnx as ox
    except ImportError as exc:
        raise RuntimeError("Instale el extra GIS: pip install -e '.[gis]'") from exc
    identifiers = list(points)
    nodes = ox.distance.nearest_nodes(
        graph,
        X=[float(points[key]["longitude"]) for key in identifiers],
        Y=[float(points[key]["latitude"]) for key in identifiers],
    )
    return dict(zip(identifiers, nodes, strict=True))


def route_lines_on_graph(
    graph: Any,
    line_rows: Iterable[Mapping[str, Any]],
    snapped_nodes: Mapping[str, Any],
    *,
    id_column: str = "id_linea",
    from_column: str = "id_desde",
    to_column: str = "id_hasta",
    weight: str = "length",
) -> dict[str, Any]:
    """Calcula rutas por IDs eléctricos; jamás usa el orden de las filas."""
    try:
        import networkx as nx
    except ImportError as exc:
        raise RuntimeError("Instale el extra GIS: pip install -e '.[gis]'") from exc
    try:
        from shapely.geometry import LineString
    except ImportError:
        LineString = None  # type: ignore[assignment,misc]
    routes, errors = {}, []
    for position, row in enumerate(line_rows, start=1):
        identifier = str(row.get(id_column) or f"LINE_{position}")
        from_id, to_id = str(row.get(from_column) or ""), str(row.get(to_column) or "")
        if from_id not in snapped_nodes or to_id not in snapped_nodes:
            errors.append(
                {"line": identifier, "error": "unknown_endpoint", "from": from_id, "to": to_id}
            )
            continue
        try:
            path = nx.shortest_path(
                graph, snapped_nodes[from_id], snapped_nodes[to_id], weight=weight
            )
        except (nx.NetworkXNoPath, nx.NodeNotFound) as exc:
            errors.append({"line": identifier, "error": "no_street_route", "detail": str(exc)})
            continue
        coordinates = [
            (float(graph.nodes[node]["x"]), float(graph.nodes[node]["y"])) for node in path
        ]
        if len(coordinates) < 2:
            errors.append({"line": identifier, "error": "route_has_less_than_two_points"})
            continue
        routes[identifier] = {
            "path_nodes": path,
            "geometry": LineString(coordinates) if LineString is not None else None,
            "coordinates": coordinates,
            "from": from_id,
            "to": to_id,
        }
    return {
        "status": "complete" if routes and not errors else "incomplete",
        "routes": routes,
        "errors": errors,
        "weight": weight,
        "crs": "EPSG:4326",
    }
