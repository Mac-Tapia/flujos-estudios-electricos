"""Ruteo de líneas eléctricas sobre calles reales de OpenStreetMap."""

from __future__ import annotations

from pathlib import Path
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


def route_geojson_on_streets(
    geojson: Mapping[str, Any], *, graph_cache: str | Path, max_snap_distance_m: float = 50.0
) -> dict[str, Any]:
    """Ajusta líneas DGS a vías OSM y conserva conectores a postes reales."""
    try:
        import networkx as nx
        import osmnx as ox
        from shapely.geometry import box
    except ImportError as exc:
        raise RuntimeError("Instale el extra GIS para rutear sobre vías OSM") from exc
    features = [dict(item) for item in geojson.get("features", [])]
    points = {
        str(item.get("properties", {}).get("id")): item["geometry"]["coordinates"]
        for item in features
        if item.get("geometry", {}).get("type") == "Point"
    }
    if not points:
        return {"type": "FeatureCollection", "features": features}
    longitudes = [float(value[0]) for value in points.values()]
    latitudes = [float(value[1]) for value in points.values()]
    cache = Path(graph_cache)
    if cache.is_file():
        graph = ox.load_graphml(cache)
    else:
        padding = 0.002
        polygon = box(
            min(longitudes) - padding,
            min(latitudes) - padding,
            max(longitudes) + padding,
            max(latitudes) + padding,
        )
        graph = ox.graph.graph_from_polygon(
            polygon, network_type="all", simplify=True, retain_all=True
        )
        cache.parent.mkdir(parents=True, exist_ok=True)
        ox.save_graphml(graph, cache)
    identifiers = list(points)
    nearest, distances = ox.distance.nearest_nodes(
        graph,
        X=[float(points[key][0]) for key in identifiers],
        Y=[float(points[key][1]) for key in identifiers],
        return_dist=True,
    )
    snapped = dict(zip(identifiers, nearest, strict=True))
    snap_distance = dict(zip(identifiers, distances, strict=True))
    undirected = ox.convert.to_undirected(graph)
    routed, failed, preserved = 0, 0, 0
    for feature in features:
        geometry, properties = feature.get("geometry", {}), feature.get("properties", {})
        if geometry.get("type") != "LineString" or properties.get("element_type") != "line":
            continue
        if properties.get("geometry_source") == "DGS_GPScoords_MATRIX":
            preserved += 1
            continue
        from_bus, to_bus = str(properties.get("from_bus") or ""), str(
            properties.get("to_bus") or ""
        )
        if from_bus not in snapped or to_bus not in snapped:
            properties["routing_status"] = "missing_georeferenced_endpoint"
            failed += 1
            continue
        if (
            float(snap_distance[from_bus]) > max_snap_distance_m
            or float(snap_distance[to_bus]) > max_snap_distance_m
        ):
            properties["routing_status"] = "no_nearby_osm_route"
            properties["from_snap_distance_m"] = round(float(snap_distance[from_bus]), 2)
            properties["to_snap_distance_m"] = round(float(snap_distance[to_bus]), 2)
            failed += 1
            continue
        try:
            path = nx.shortest_path(
                undirected, snapped[from_bus], snapped[to_bus], weight="length"
            )
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            properties["routing_status"] = "no_osm_route"
            failed += 1
            continue
        road_coordinates: list[list[float]] = []
        if len(path) == 1:
            node = undirected.nodes[path[0]]
            road_coordinates = [[float(node["x"]), float(node["y"])]]
        else:
            for left, right in zip(path, path[1:]):
                candidates = undirected.get_edge_data(left, right) or {}
                edge = min(candidates.values(), key=lambda item: float(item.get("length", 0)))
                edge_geometry = edge.get("geometry")
                if edge_geometry is None:
                    segment = [
                        [float(undirected.nodes[left]["x"]), float(undirected.nodes[left]["y"])],
                        [float(undirected.nodes[right]["x"]), float(undirected.nodes[right]["y"])],
                    ]
                else:
                    segment = [[float(x), float(y)] for x, y in edge_geometry.coords]
                left_coordinate = [
                    float(undirected.nodes[left]["x"]),
                    float(undirected.nodes[left]["y"]),
                ]
                if segment[-1] == left_coordinate:
                    segment.reverse()
                road_coordinates.extend(segment[1:] if road_coordinates else segment)
        original_start = [float(value) for value in points[from_bus]]
        original_end = [float(value) for value in points[to_bus]]
        geometry["coordinates"] = [original_start, *road_coordinates, original_end]
        properties.update(
            {
                "routing_status": "routed_on_osm"
                if len(path) > 1
                else "connected_to_same_osm_node",
                "routing_source": "OpenStreetMap",
                "from_snap_distance_m": round(float(snap_distance[from_bus]), 2),
                "to_snap_distance_m": round(float(snap_distance[to_bus]), 2),
            }
        )
        routed += 1
    return {
        "type": "FeatureCollection",
        "features": features,
        "routing": {
            "source": "OpenStreetMap",
            "network_type": "all",
            "routed_lines": routed,
            "unrouted_lines": failed,
            "preserved_dgs_routes": preserved,
            "max_snap_distance_m": max_snap_distance_m,
            "rule": "electrical endpoint -> nearest OSM node -> shortest road path -> endpoint",
        },
    }
