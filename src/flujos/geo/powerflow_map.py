"""Mapa HTML interactivo de topología y resultados eléctricos."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from flujos.solvers.base import PowerFlowResult


def neutral_result_layers(
    result: PowerFlowResult,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    """Adapta resultados de pandapower/OpenDSS/PowerFactory al mapa común."""
    buses = {
        row.bus_id: {"voltage_pu": row.voltage_pu, "angle_deg": row.angle_deg}
        for row in result.buses
    }
    lines = {row.line_id: {"loading_percent": row.loading_percent} for row in result.lines}
    return buses, lines


def voltage_color(value: float, *, minimum: float = 0.95, maximum: float = 1.05) -> str:
    if value < minimum:
        return "#2563eb"
    if value > maximum:
        return "#dc2626"
    return "#16a34a"


def loading_color(value: float) -> str:
    if value > 100:
        return "#dc2626"
    if value > 80:
        return "#f59e0b"
    return "#16a34a"


def create_powerflow_map(
    *,
    coordinates: Mapping[str, Mapping[str, float]],
    routes: Mapping[str, Mapping[str, Any]],
    bus_results: Mapping[str, Mapping[str, Any]],
    line_results: Mapping[str, Mapping[str, Any]],
    output_path: str | Path,
    tiles: str = "OpenStreetMap",
) -> Path:
    try:
        import folium
    except ImportError as exc:
        raise RuntimeError("Instale el extra GIS: pip install -e '.[gis]'") from exc
    if not coordinates:
        raise ValueError("Se requieren coordenadas geográficas")
    center_lat = sum(float(point["latitude"]) for point in coordinates.values()) / len(coordinates)
    center_lon = sum(float(point["longitude"]) for point in coordinates.values()) / len(coordinates)
    map_object = folium.Map(
        location=[center_lat, center_lon], tiles=tiles, zoom_start=14, control_scale=True
    )
    for identifier, point in coordinates.items():
        result = bus_results.get(identifier) or {}
        voltage = result.get("voltage_pu")
        color = voltage_color(float(voltage)) if isinstance(voltage, (int, float)) else "#6b7280"
        popup = f"<b>{identifier}</b><br>Tensión: {voltage if voltage is not None else 'sin resultado'} pu"
        folium.CircleMarker(
            location=[point["latitude"], point["longitude"]],
            radius=6,
            color=color,
            fill=True,
            fill_color=color,
            popup=popup,
            tooltip=identifier,
        ).add_to(map_object)
    for identifier, route in routes.items():
        result = line_results.get(identifier) or {}
        loading = result.get("loading_percent")
        color = loading_color(float(loading)) if isinstance(loading, (int, float)) else "#6b7280"
        coordinates_lat_lon = [
            [latitude, longitude] for longitude, latitude in route["coordinates"]
        ]
        popup = f"<b>{identifier}</b><br>Cargabilidad: {loading if loading is not None else 'sin resultado'} %<br>Pérdidas: {result.get('losses_mw', 'sin resultado')} MW"
        folium.PolyLine(
            coordinates_lat_lon,
            color=color,
            weight=5,
            opacity=0.85,
            popup=popup,
            tooltip=identifier,
        ).add_to(map_object)
    folium.LayerControl().add_to(map_object)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    map_object.save(str(target))
    return target
