"""Adaptador del ASCII de CYMDIST al contrato eléctrico neutral."""

from __future__ import annotations

from collections import defaultdict, deque
import colorsys
from math import acos, sin
from typing import Any

from flujos.ingestion.consolidator import ConsolidationError
from flujos.solvers.base import Bus, ExternalGrid, Line, Load, NetworkModel


def _table(datasets: dict[str, list[dict[str, Any]]], suffix: str) -> list[dict[str, Any]]:
    suffix = f"::{suffix.upper()}"
    return [row for name, rows in datasets.items() if name.upper().endswith(suffix) for row in rows]


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return default


def build_cyme_network_model(contract: dict[str, Any]) -> NetworkModel:
    """Construye la red CYME aun sin MDB, señalando los parámetros inferidos.

    CYME guarda la conectividad en SECTION, las fuentes en SOURCE y vincula
    cargas por (SectionID, DeviceNumber). Cuando el catálogo no está incluido,
    se aplican parámetros conservadores diferenciados para línea aérea/cable.
    """
    datasets = contract.get("datasets", {})
    nodes = _table(datasets, "NODE")
    sections = _table(datasets, "SECTION")
    sources = _table(datasets, "SOURCE")
    configurations = _table(datasets, "LINECONFIGURATION")
    load_devices = _table(datasets, "LOADS")
    customers = _table(datasets, "CUSTOMERLOADS")
    if not nodes or not sections or not sources:
        raise ConsolidationError("Paquete CYME sin NODE, SECTION o SOURCE utilizables")

    known_nodes = {str(row.get("NodeID") or "").strip() for row in nodes}
    known_nodes.discard("")
    section_by_id: dict[str, dict[str, Any]] = {}
    adjacency: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for row in sections:
        section_id = str(row.get("SectionID") or "").strip()
        start = str(row.get("FromNodeID") or "").strip()
        end = str(row.get("ToNodeID") or "").strip()
        if not section_id.startswith("SEC_") or start not in known_nodes or end not in known_nodes or start == end:
            continue
        section_by_id.setdefault(section_id, row)
        adjacency[start].append((end, section_id))
        adjacency[end].append((start, section_id))

    source_voltage: dict[str, float] = {}
    for row in sources:
        node = str(row.get("NodeID") or "").strip()
        voltage = _number(row.get("DesiredVoltage"))
        if node in known_nodes and voltage > 0:
            source_voltage[node] = voltage
    if not source_voltage:
        raise ConsolidationError("Paquete CYME sin fuentes con tensión nominal válida")

    # Conserva únicamente islas energizadas y propaga la tensión de su fuente.
    voltage_by_node: dict[str, float] = {}
    queue = deque(source_voltage.items())
    while queue:
        node, voltage = queue.popleft()
        if node in voltage_by_node:
            continue
        voltage_by_node[node] = voltage
        queue.extend((neighbor, voltage) for neighbor, _ in adjacency[node] if neighbor not in voltage_by_node)

    configuration_by_section = {
        str(row.get("SectionID") or "").strip(): row for row in configurations
    }
    lines: list[Line] = []
    for section_id, row in section_by_id.items():
        start, end = str(row["FromNodeID"]).strip(), str(row["ToNodeID"]).strip()
        if start not in voltage_by_node or end not in voltage_by_node:
            continue
        configuration = configuration_by_section.get(section_id, {})
        overhead = str(configuration.get("Overhead") or "1").strip() != "0"
        length_m = max(_number(configuration.get("Length"), 1.0), 0.001)
        # Supuestos documentados, sólo cuando el ASCII no transporta el catálogo.
        r, x, ampacity = (0.40, 0.35, 0.40) if overhead else (0.25, 0.12, 0.30)
        lines.append(Line(section_id, start, end, length_m / 1000.0, r, x, 0.0, ampacity))

    load_location = {
        (str(row.get("SectionID") or "").strip(), str(row.get("DeviceNumber") or "").strip()):
        str(row.get("Location") or "1").strip()
        for row in load_devices
    }
    loads: list[Load] = []
    for index, row in enumerate(customers):
        section_id = str(row.get("SectionID") or "").strip()
        section = section_by_id.get(section_id)
        if not section:
            continue
        location = load_location.get((section_id, str(row.get("DeviceNumber") or "").strip()), "1")
        bus = str(section.get("ToNodeID") if location in {"1", "T", "TO"} else section.get("FromNodeID")).strip()
        if bus not in voltage_by_node:
            continue
        kva = max(_number(row.get("ConnectedKVA")), 0.0)
        pf = min(max(abs(_number(row.get("Value2"), 1.0)), 0.01), 1.0)
        p_mw = kva * pf / 1000.0
        q_mvar = kva * sin(acos(pf)) / 1000.0
        identifier = str(row.get("CustomerNumber") or f"{section_id}:{index}").strip()
        loads.append(Load(identifier, bus, p_mw, q_mvar, True))

    model = NetworkModel(
        name=str(contract.get("system_id") or "CYME network"),
        buses=tuple(Bus(node, voltage) for node, voltage in voltage_by_node.items()),
        lines=tuple(lines),
        loads=tuple(loads),
        external_grids=tuple(ExternalGrid(node) for node in source_voltage if node in voltage_by_node),
        metadata={
            "revision": str(contract.get("revision") or ""),
            "source_sha256": str(contract.get("content_sha256") or ""),
            "import_format": "CYME ASCII",
            "parameter_quality": "estimated_without_equipment_catalog",
            "line_parameter_assumption": "overhead r=0.40 x=0.35 ohm/km; underground r=0.25 x=0.12 ohm/km",
        },
    )
    model.validate()
    return model


def build_cyme_geojson(contract: dict[str, Any]) -> dict[str, Any]:
    """Genera el plano CYME previo al cálculo conservando su topología y coordenadas."""
    datasets = contract.get("datasets", {})
    node_rows = _table(datasets, "NODE")
    section_rows = _table(datasets, "SECTION")
    source_rows = _table(datasets, "SOURCE")
    source_nodes = {str(row.get("NodeID") or "").strip() for row in source_rows}
    source_name = {
        str(row.get("NodeID") or "").strip(): str(row.get("NetworkID") or row.get("SourceID") or "").strip()
        for row in source_rows
    }
    intermediate_rows = _table(datasets, "INTERMEDIATENODE")
    coordinates: dict[str, tuple[float, float]] = {}
    raw_coordinates: dict[str, tuple[float, float]] = {}
    for row in node_rows:
        identifier = str(row.get("NodeID") or "").strip()
        x, y = _number(row.get("CoordX"), float("nan")), _number(row.get("CoordY"), float("nan"))
        if identifier and x == x and y == y:
            raw_coordinates[identifier] = (x, y)
    try:
        from pyproj import Transformer

        transformer = Transformer.from_crs("EPSG:32718", "EPSG:4326", always_xy=True)
        coordinates = {key: transformer.transform(*point) for key, point in raw_coordinates.items()}
        transform_point = lambda point: transformer.transform(*point)
        coordinate_system = "WGS84 transformed from UTM 18S"
    except (ImportError, ValueError):
        coordinates = raw_coordinates
        transform_point = lambda point: point
        coordinate_system = "CYME source coordinates"
    intermediate_by_section: dict[str, list[tuple[int, list[float]]]] = defaultdict(list)
    for row in intermediate_rows:
        section_id = str(row.get("SectionID") or "").strip()
        x, y = _number(row.get("CoordX"), float("nan")), _number(row.get("CoordY"), float("nan"))
        if not section_id.startswith("SEC_") or x != x or y != y:
            continue
        sequence = int(_number(row.get("SeqNumber"), len(intermediate_by_section[section_id])))
        intermediate_by_section[section_id].append((sequence, list(transform_point((x, y)))))
    topology: dict[str, list[str]] = defaultdict(list)
    for row in section_rows:
        section_id = str(row.get("SectionID") or "").strip()
        start, end = str(row.get("FromNodeID") or "").strip(), str(row.get("ToNodeID") or "").strip()
        if section_id.startswith("SEC_") and start in coordinates and end in coordinates:
            topology[start].append(end)
            topology[end].append(start)
    # Voronoi topológico multi-fuente: cada barra hereda la salida eléctrica
    # más cercana en número de ramas. Componentes separados quedan naturalmente
    # asociados a su propia subestación/alimentador.
    feeder_source: dict[str, str] = {}
    feeder_depth: dict[str, int] = {}
    queue = deque((node, node, 0) for node in sorted(source_nodes) if node in coordinates)
    while queue:
        node, source, depth = queue.popleft()
        if node in feeder_source:
            continue
        feeder_source[node] = source
        feeder_depth[node] = depth
        queue.extend((neighbor, source, depth + 1) for neighbor in topology[node] if neighbor not in feeder_source)

    def feeder_color(source: str) -> str:
        index = sorted(source_nodes).index(source) if source in source_nodes else 0
        red, green, blue = colorsys.hsv_to_rgb((index * 0.61803398875) % 1.0, 0.68, 0.78)
        return f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"
    features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "id": identifier,
            "geometry": {"type": "Point", "coordinates": list(point)},
            "properties": {"id": identifier, "name": identifier, "element_type": "external_grid" if identifier in source_nodes else "bus", "compliance_status": "no_result", "feeder_id": source_name.get(feeder_source.get(identifier, ""), feeder_source.get(identifier, "unassigned")), "feeder_color": feeder_color(feeder_source.get(identifier, ""))},
        }
        for identifier, point in coordinates.items()
    ]
    seen: set[str] = set()
    section_endpoints: dict[str, tuple[str, str]] = {}
    for row in section_rows:
        identifier = str(row.get("SectionID") or "").strip()
        start, end = str(row.get("FromNodeID") or "").strip(), str(row.get("ToNodeID") or "").strip()
        if not identifier.startswith("SEC_") or identifier in seen or start not in coordinates or end not in coordinates:
            continue
        seen.add(identifier)
        section_endpoints[identifier] = (start, end)
        upstream, downstream = (start, end) if feeder_depth.get(start, 0) <= feeder_depth.get(end, 0) else (end, start)
        from_feeder = source_name.get(feeder_source.get(start, ""), feeder_source.get(start, "unassigned"))
        to_feeder = source_name.get(feeder_source.get(end, ""), feeder_source.get(end, "unassigned"))
        is_tie = feeder_source.get(start) != feeder_source.get(end)
        features.append(
            {
                "type": "Feature",
                "id": identifier,
                "geometry": {"type": "LineString", "coordinates": [list(coordinates[start]), *[point for _, point in sorted(intermediate_by_section.get(identifier, []))], list(coordinates[end])]},
                "properties": {"id": identifier, "name": identifier, "element_type": "line", "from_bus": start, "to_bus": end, "upstream_bus": upstream, "downstream_bus": downstream, "electrical_depth": min(feeder_depth.get(start, 0), feeder_depth.get(end, 0)), "terminal_branch": len(topology[downstream]) <= 1, "energized_from": feeder_source.get(upstream), "compliance_status": "no_result", "geometry_source": "CYME_INTERMEDIATE_NODES" if identifier in intermediate_by_section else "electrical_endpoints", "feeder_id": "tie" if is_tie else from_feeder, "feeder_color": "#6b7280" if is_tie else feeder_color(feeder_source.get(start, "")), "from_feeder_id": from_feeder, "to_feeder_id": to_feeder, "in_service": not is_tie, "normally_open": is_tie, "network_role": "tie" if is_tie else "feeder_branch"},
            }
        )
    customer_by_device = {(str(row.get("SectionID") or ""), str(row.get("DeviceNumber") or "")): row for row in _table(datasets, "CUSTOMERLOADS")}
    load_rows = _table(datasets, "LOADS")
    for row in load_rows:
        section_id, device = str(row.get("SectionID") or "").strip(), str(row.get("DeviceNumber") or "").strip()
        endpoints = section_endpoints.get(section_id)
        if not endpoints:
            continue
        start, end = endpoints
        customer = customer_by_device.get((section_id, device), {})
        kva = max(_number(customer.get("ConnectedKVA")), 0.0)
        pf = min(max(abs(_number(customer.get("Value2"), 1.0)), 0.01), 1.0)
        source = feeder_source.get(start, "")
        common = {"section_id": section_id, "feeder_id": source_name.get(source, source or "unassigned"), "feeder_color": feeder_color(source), "phase": customer.get("Phase"), "status": customer.get("Status")}
        features.append({"type": "Feature", "id": device, "geometry": {"type": "Point", "coordinates": list(coordinates[end])}, "properties": {**common, "id": device, "name": device, "element_type": "load", "bus": end, "p_mw": kva * pf / 1000.0, "q_mvar": kva * sin(acos(pf)) / 1000.0, "connected_kva": kva, "power_factor": pf, "customer_count": customer.get("NumberOfCustomer")}})
    feeder_rows: list[dict[str, Any]] = []
    source_only: list[str] = []
    for source in sorted(source_nodes):
        assigned = {node for node, owner in feeder_source.items() if owner == source}
        branch_count = sum(
            1 for start, end in section_endpoints.values()
            if feeder_source.get(start) == source and feeder_source.get(end) == source
        )
        if not branch_count:
            source_only.append(source_name.get(source, source))
            continue
        reached: set[str] = set()
        pending = deque([source])
        while pending:
            node = pending.popleft()
            if node in reached or node not in assigned:
                continue
            reached.add(node)
            pending.extend(neighbor for neighbor in topology[node] if neighbor in assigned)
        feeder_rows.append({
            "id": source_name.get(source, source),
            "source_node": source,
            "color": feeder_color(source),
            "status": "continuous" if reached == assigned else "discontinuous",
            "nodes": len(assigned),
            "branches": branch_count,
            "terminal_branches": sum(1 for feature in features if feature.get("properties", {}).get("element_type") == "line" and feature["properties"].get("energized_from") == source and feature["properties"].get("terminal_branch")),
            "loads": sum(1 for feature in features if feature.get("properties", {}).get("element_type") == "load" and feature["properties"].get("feeder_id") == source_name.get(source, source)),
        })
    feeder_validation = {
        "ok": bool(feeder_rows) and all(item["status"] == "continuous" for item in feeder_rows),
        "active_feeders": len(feeder_rows),
        "continuous_feeders": sum(item["status"] == "continuous" for item in feeder_rows),
        "source_only_count": len(source_only),
        "source_only": source_only,
        "tie_count": sum(feature.get("properties", {}).get("network_role") == "tie" for feature in features),
    }
    return {
        "type": "FeatureCollection",
        "features": features,
        "stage": "model_preview",
        "calculation_results": False,
        "coordinate_system": coordinate_system,
        "counts": {"nodes": len(raw_coordinates), "sections": len(seen), "loads": len(load_rows), "distribution_transformers_inferred": 0},
        "feeders": feeder_rows,
        "feeder_validation": feeder_validation,
    }
