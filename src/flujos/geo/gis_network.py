"""Carga GIS por identificadores y compatibilidad geográfica de pandapower."""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from flujos.solvers.base import Bus, ExternalGrid, Line, Load, NetworkModel

SUPPORTED_GIS_SUFFIXES = {".shp", ".gdb", ".kml", ".kmz", ".geojson", ".json", ".gpkg"}


@dataclass(frozen=True)
class GISColumnMap:
    substation_id: str = "id_subest"
    nominal_kv: str = "vn_kv"
    is_slack: str = "is_slack"
    load_p_mw: str = "p_mw"
    load_q_mvar: str = "q_mvar"
    line_id: str = "id_linea"
    line_from: str = "id_desde"
    line_to: str = "id_hasta"
    line_length_km: str = "length_km"
    line_r_ohm_km: str = "r_ohm_per_km"
    line_x_ohm_km: str = "x_ohm_per_km"
    line_c_nf_km: str = "c_nf_per_km"
    line_max_i_ka: str = "max_i_ka"


def read_gis_layer(path: str | Path, *, layer: str | None = None) -> Any:
    """Lee una capa con GeoPandas y siempre la devuelve en WGS84 (EPSG:4326)."""
    source = Path(path)
    if source.suffix.lower() not in SUPPORTED_GIS_SUFFIXES:
        raise ValueError(f"Formato GIS no soportado: {source.suffix}")
    try:
        import geopandas as gpd
    except ImportError as exc:
        raise RuntimeError("Instale el extra GIS: pip install -e '.[gis]'") from exc
    kwargs: dict[str, Any] = {"layer": layer} if layer else {}
    read_source: str | Path = source
    if source.suffix.lower() == ".gdb":
        kwargs["driver"] = "OpenFileGDB"
    elif source.suffix.lower() == ".kml":
        kwargs["driver"] = "KML"
    elif source.suffix.lower() == ".kmz":
        read_source = f"/vsizip/{source.resolve()}"
    frame = gpd.read_file(read_source, **kwargs)
    if frame.crs is None:
        raise ValueError(f"La capa no declara CRS: {source}")
    return frame.to_crs(epsg=4326)


def aggregate_loads_by_substation(
    rows: Iterable[Mapping[str, Any]],
    *,
    id_column: str = "id_subest",
    p_column: str = "p_mw",
    q_column: str = "q_mvar",
) -> dict[str, dict[str, float]]:
    """Agrupa por ID, independientemente del orden o geometría de las filas."""
    grouped: dict[str, dict[str, float]] = {}
    for position, row in enumerate(rows, start=1):
        identifier = str(row.get(id_column) or "").strip()
        if not identifier:
            warnings.warn(f"[AVISO] carga fila {position} sin {id_column}", stacklevel=2)
            continue
        try:
            p_mw = float(row.get(p_column) or 0)
            q_mvar = float(row.get(q_column) or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Carga {identifier}: potencia no numérica") from exc
        target = grouped.setdefault(identifier, {"p_mw": 0.0, "q_mvar": 0.0, "row_count": 0.0})
        target["p_mw"] += p_mw
        target["q_mvar"] += q_mvar
        target["row_count"] += 1
    return grouped


def warn_unknown_substations(
    rows: Iterable[Mapping[str, Any]],
    known_ids: Iterable[str],
    *,
    id_columns: tuple[str, ...] = ("id_subest",),
    label: str = "elemento",
) -> list[str]:
    known = {str(value) for value in known_ids}
    unknown: list[str] = []
    for row in rows:
        for column in id_columns:
            value = str(row.get(column) or "").strip()
            if value and value not in known:
                unknown.append(value)
                warnings.warn(
                    f"[AVISO] {label} referencia subestación inexistente: {value}", stacklevel=2
                )
    return sorted(set(unknown))


def set_pandapower_bus_geodata(
    net: Any, bus_index: int, *, longitude: float, latitude: float
) -> str:
    """Escribe GeoJSON moderno o bus_geodata legado, según la red instalada."""
    point = json.dumps(
        {"type": "Point", "coordinates": [float(longitude), float(latitude)]}, separators=(",", ":")
    )
    if hasattr(net, "bus") and "geo" in getattr(net.bus, "columns", ()):
        net.bus.at[bus_index, "geo"] = point
        return "net.bus.geo"
    if hasattr(net, "bus_geodata"):
        net.bus_geodata.loc[bus_index, "x"] = float(longitude)
        net.bus_geodata.loc[bus_index, "y"] = float(latitude)
        return "net.bus_geodata"
    if hasattr(net, "bus"):
        net.bus.loc[bus_index, "geo"] = point
        return "net.bus.geo"
    raise TypeError("El objeto no expone tablas geográficas compatibles con pandapower")


def create_aggregated_loads(
    pp: Any,
    net: Any,
    bus_by_substation: Mapping[str, int],
    load_rows: Iterable[Mapping[str, Any]],
    *,
    id_column: str = "id_subest",
    p_column: str = "p_mw",
    q_column: str = "q_mvar",
) -> dict[str, Any]:
    grouped = aggregate_loads_by_substation(
        load_rows, id_column=id_column, p_column=p_column, q_column=q_column
    )
    unknown = warn_unknown_substations(
        ({id_column: key} for key in grouped),
        bus_by_substation,
        id_columns=(id_column,),
        label="carga",
    )
    created = {}
    for identifier, totals in grouped.items():
        if identifier in unknown:
            continue
        created[identifier] = pp.create_load(
            net,
            bus=bus_by_substation[identifier],
            p_mw=totals["p_mw"],
            q_mvar=totals["q_mvar"],
            name=f"LOAD_{identifier}",
        )
    return {"created": created, "unknown_substations": unknown, "aggregated": grouped}


def _records(frame: Any) -> list[dict[str, Any]]:
    return (
        list(frame.to_dict("records"))
        if hasattr(frame, "to_dict")
        else [dict(row) for row in frame]
    )


def build_network_from_gis_layers(
    substations: Any,
    loads: Any,
    lines: Any,
    *,
    columns: GISColumnMap = GISColumnMap(),
    name: str = "GIS distribution network",
) -> dict[str, Any]:
    """Construye la red por IDs de atributos; el orden de dibujo nunca interviene."""
    substation_rows, load_rows, line_rows = map(_records, (substations, loads, lines))
    buses: list[Bus] = []
    bus_ids: set[str] = set()
    slack_ids: list[str] = []
    coordinates: dict[str, dict[str, float]] = {}
    for position, row in enumerate(substation_rows, start=1):
        identifier = str(row.get(columns.substation_id) or "").strip()
        if not identifier:
            raise ValueError(f"Subestación fila {position} sin {columns.substation_id}")
        if identifier in bus_ids:
            raise ValueError(f"ID de subestación duplicado: {identifier}")
        try:
            nominal_kv = float(row[columns.nominal_kv])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Subestación {identifier} sin tensión nominal válida") from exc
        buses.append(Bus(identifier, nominal_kv))
        bus_ids.add(identifier)
        if bool(row.get(columns.is_slack)):
            slack_ids.append(identifier)
        geometry = row.get("geometry")
        if geometry is not None and getattr(geometry, "geom_type", "") == "Point":
            coordinates[identifier] = {
                "longitude": float(geometry.x),
                "latitude": float(geometry.y),
            }
    if len(slack_ids) != 1:
        raise ValueError("Debe declararse exactamente una subestación slack")

    grouped = aggregate_loads_by_substation(
        load_rows,
        id_column=columns.substation_id,
        p_column=columns.load_p_mw,
        q_column=columns.load_q_mvar,
    )
    unknown_loads = sorted(set(grouped) - bus_ids)
    for identifier in unknown_loads:
        warnings.warn(
            f"[AVISO] carga referencia subestación inexistente: {identifier}", stacklevel=2
        )
    model_loads = tuple(
        Load(f"LOAD_{identifier}", identifier, values["p_mw"], values["q_mvar"])
        for identifier, values in grouped.items()
        if identifier in bus_ids
    )

    model_lines: list[Line] = []
    unknown_lines: set[str] = set()
    for position, row in enumerate(line_rows, start=1):
        identifier = str(row.get(columns.line_id) or f"LINE_{position}").strip()
        from_bus = str(row.get(columns.line_from) or "").strip()
        to_bus = str(row.get(columns.line_to) or "").strip()
        unknown = {value for value in (from_bus, to_bus) if value not in bus_ids}
        if unknown:
            unknown_lines.update(unknown)
            warnings.warn(
                f"[AVISO] línea {identifier} referencia subestación inexistente: {sorted(unknown)}",
                stacklevel=2,
            )
            continue
        try:
            model_lines.append(
                Line(
                    identifier,
                    from_bus,
                    to_bus,
                    float(row[columns.line_length_km]),
                    float(row[columns.line_r_ohm_km]),
                    float(row[columns.line_x_ohm_km]),
                    float(row.get(columns.line_c_nf_km) or 0),
                    float(row[columns.line_max_i_ka]),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Línea {identifier} con parámetros eléctricos incompletos") from exc
    model = NetworkModel(
        name=name,
        buses=tuple(buses),
        lines=tuple(model_lines),
        loads=model_loads,
        external_grids=(ExternalGrid(slack_ids[0]),),
        metadata={"source": "GIS", "matching": "attribute_id_not_row_order"},
    )
    model.validate()
    return {
        "model": model,
        "coordinates_wgs84": coordinates,
        "load_aggregation": grouped,
        "unknown_load_substations": unknown_loads,
        "unknown_line_substations": sorted(unknown_lines),
    }
