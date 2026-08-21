"""Exportación geográfica de propuestas (KML / Google Earth / mapa HTML).

Las coordenadas se leen del modelo PowerFactory si existen (GPSlat/GPSlon);
si no, se usa centro fallback de config/norms.yaml (Lima) con offsets simbólicos
solo para visualización — el usuario debe anclar el trazado real en Earth/PF.
"""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flujos import config
from flujos.norms import geography_settings

from .gis_network import (
    GISColumnMap,
    aggregate_loads_by_substation,
    build_network_from_gis_layers,
    create_aggregated_loads,
    read_gis_layer,
    set_pandapower_bus_geodata,
    warn_unknown_substations,
)
from .powerflow_map import create_powerflow_map, neutral_result_layers
from .street_routing import download_street_graph, nearest_street_nodes, route_lines_on_graph


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def extract_element_coordinates(bridge: Any, element_name: str) -> dict[str, float] | None:
    """Intenta leer GPS de un Elm* por nombre (varios atributos posibles)."""
    if bridge is None or bridge.app is None:
        return None
    try:
        obj = bridge.app.GetCalcRelevantObjects(f"*.Elm*,{element_name}", 1)
        # API puede devolver lista; buscar match exacto loc_name
        candidates = list(obj or []) if obj is not None else []
    except Exception:
        candidates = []
        try:
            # Búsqueda amplia en caché
            for group in (
                bridge.cache.buses,
                bridge.cache.lines,
                bridge.cache.transformers,
            ):
                candidates.extend(group)
        except Exception:
            return None

    from flujos.studies._helpers import object_name, safe_attr

    for o in candidates:
        if object_name(o) != element_name:
            continue
        for lat_k, lon_k in (
            ("GPSlat", "GPSlon"),
            ("e:GPSlatitude", "e:GPSlongitude"),
            ("sSite.GPSlat", "sSite.GPSlon"),
            ("lat", "lon"),
        ):
            lat = safe_attr(o, lat_k)
            lon = safe_attr(o, lon_k)
            if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                if abs(float(lat)) > 1e-6 or abs(float(lon)) > 1e-6:
                    return {"lat": float(lat), "lon": float(lon)}
    return None


def _fallback_points(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    geo = geography_settings()
    center = geo.get("default_map_center") or {"lat": -12.0464, "lon": -77.0428}
    base_lat = float(center.get("lat", -12.0464))
    base_lon = float(center.get("lon", -77.0428))
    pts = []
    for i, a in enumerate(actions):
        # Offset simbólico ~1 km — solo para previsualizar; marcar approximate=True
        pts.append(
            {
                "element": a.get("element"),
                "action": a.get("action"),
                "lat": base_lat + 0.008 * (i % 5),
                "lon": base_lon + 0.008 * (i // 5),
                "approximate": True,
                "investment_proxy": a.get("investment_proxy"),
                "severity": a.get("severity"),
            }
        )
    return pts


def build_corridor_features(
    plan: dict[str, Any],
    *,
    bridge: Any = None,
) -> list[dict[str, Any]]:
    actions = list((plan or {}).get("actions") or [])
    features: list[dict[str, Any]] = []
    for a in actions:
        name = str(a.get("element") or "")
        coords = extract_element_coordinates(bridge, name) if bridge else None
        if coords:
            features.append(
                {
                    "element": name,
                    "action": a.get("action"),
                    "lat": coords["lat"],
                    "lon": coords["lon"],
                    "approximate": False,
                    "investment_proxy": a.get("investment_proxy"),
                    "severity": a.get("severity"),
                }
            )
    if not features and actions:
        features = _fallback_points(actions)
    return features


def export_kml(
    features: list[dict[str, Any]],
    path: Path | None = None,
    *,
    name: str = "flujos_propuestas",
) -> Path:
    config.ensure_output_dirs()
    out_dir = config.OUTPUTS_DIR / "geo"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = path or (out_dir / f"{name}_{_stamp()}.kml")

    placemarks = []
    for f in features:
        lat, lon = f["lat"], f["lon"]
        desc = (
            f"action={f.get('action')}; severity={f.get('severity')}; approx={f.get('approximate')}"
        )
        placemarks.append(
            f"""
      <Placemark>
        <name>{html.escape(str(f.get("element")))}</name>
        <description>{html.escape(desc)}</description>
        <Point><coordinates>{lon},{lat},0</coordinates></Point>
      </Placemark>"""
        )
    # Línea de corredor si hay ≥2 puntos
    line = ""
    if len(features) >= 2:
        coords = " ".join(f"{f['lon']},{f['lat']},0" for f in features)
        line = f"""
      <Placemark>
        <name>Corredor propuesto</name>
        <LineString><coordinates>{coords}</coordinates></LineString>
      </Placemark>"""

    kml = f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>{html.escape(name)}</name>
    <description>Propuestas de planificación flujos — verificar rutas/vías en Google Earth</description>
    {"".join(placemarks)}
    {line}
  </Document>
</kml>
"""
    path.write_text(kml, encoding="utf-8")
    return path


def google_earth_web_url(features: list[dict[str, Any]]) -> str:
    if not features:
        geo = geography_settings().get("default_map_center") or {}
        lat = geo.get("lat", -12.0464)
        lon = geo.get("lon", -77.0428)
        return f"https://earth.google.com/web/@{lat},{lon},500a,1000d,35y,0h,0t,0r"
    f0 = features[0]
    return f"https://earth.google.com/web/@{f0['lat']},{f0['lon']},800a,1200d,35y,0h,0t,0r"


def export_map_html(
    features: list[dict[str, Any]],
    path: Path | None = None,
    *,
    kml_path: Path | None = None,
) -> Path:
    config.ensure_output_dirs()
    out_dir = config.OUTPUTS_DIR / "geo"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = path or (out_dir / f"map_{_stamp()}.html")
    earth = google_earth_web_url(features)
    payload = json.dumps(features, ensure_ascii=False)
    kml_note = html.escape(str(kml_path)) if kml_path else ""
    doc = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"/>
<title>flujos — corredores propuestos</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#map{{height:100%;margin:0}} .bar{{padding:8px;font:14px sans-serif;background:#111;color:#eee}}</style>
</head><body>
<div class="bar">
  Verificar rutas/vías:
  <a href="{html.escape(earth)}" target="_blank" rel="noopener">Abrir Google Earth Web</a>
  | KML: {kml_note}
</div>
<div id="map"></div>
<script>
const feats = {payload};
const map = L.map('map');
L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
  maxZoom: 18, attribution: '&copy; OpenStreetMap'
}}).addTo(map);
const latlngs = [];
feats.forEach(f => {{
  const ll = [f.lat, f.lon];
  latlngs.push(ll);
  L.marker(ll).addTo(map).bindPopup(
    `<b>${{f.element}}</b><br/>${{f.action}}<br/>approx=${{f.approximate}}`
  );
}});
if (latlngs.length >= 2) L.polyline(latlngs, {{color:'#c0392b'}}).addTo(map);
if (latlngs.length) map.fitBounds(latlngs, {{padding:[30,30]}});
else map.setView([-12.0464,-77.0428], 6);
</script>
</body></html>
"""
    path.write_text(doc, encoding="utf-8")
    return path


def export_plan_geography(
    plan: dict[str, Any],
    *,
    bridge: Any = None,
    stem: str | None = None,
) -> dict[str, Any]:
    """Genera KML + HTML + URL Google Earth para un plan de refuerzo."""
    stem = stem or f"propuesta_{_stamp()}"
    features = build_corridor_features(plan, bridge=bridge)
    kml = export_kml(features, name=stem)
    html_path = export_map_html(features, kml_path=kml)
    return {
        "n_features": len(features),
        "approximate_coords": any(f.get("approximate") for f in features),
        "kml": str(kml),
        "map_html": str(html_path),
        "google_earth_url": google_earth_web_url(features),
        "features": features,
    }


def export_siting_geography(
    substations: list[dict[str, Any]],
    load_points: list[dict[str, Any]],
    labels: list[int],
    *,
    stem: str | None = None,
) -> dict[str, Any]:
    """KML/HTML de SE propuestas + cargas coloreadas por celda Voronoi."""
    stem = stem or f"siting_se_{_stamp()}"
    features: list[dict[str, Any]] = []
    for se in substations:
        features.append(
            {
                "element": se.get("element"),
                "action": "substation_proposed",
                "lat": se["lat"],
                "lon": se["lon"],
                "approximate": False,
                "severity": se.get("demand_mw"),
                "investment_proxy": se.get("suggested_tr_mva"),
            }
        )
    for i, p in enumerate(load_points):
        cell = labels[i] if i < len(labels) else -1
        features.append(
            {
                "element": f"{p.get('name')}_cell{cell}",
                "action": f"load_cell_{cell}",
                "lat": p["lat"],
                "lon": p["lon"],
                "approximate": p.get("source") != "powerfactory",
                "severity": p.get("p_mw"),
                "investment_proxy": None,
            }
        )
    kml = export_kml(features, name=stem)
    html_path = export_map_html(features, kml_path=kml)
    return {
        "n_features": len(features),
        "kml": str(kml),
        "map_html": str(html_path),
        "google_earth_url": google_earth_web_url(features),
        "features": features,
    }


__all__ = [
    "extract_element_coordinates",
    "build_corridor_features",
    "export_kml",
    "export_map_html",
    "google_earth_web_url",
    "export_plan_geography",
    "export_siting_geography",
    "aggregate_loads_by_substation",
    "create_aggregated_loads",
    "read_gis_layer",
    "set_pandapower_bus_geodata",
    "warn_unknown_substations",
    "GISColumnMap",
    "build_network_from_gis_layers",
    "download_street_graph",
    "nearest_street_nodes",
    "route_lines_on_graph",
    "create_powerflow_map",
    "neutral_result_layers",
]
