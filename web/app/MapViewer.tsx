"use client";

import type { GeoJsonObject } from "geojson";
import { useEffect, useRef } from "react";

function escapeXml(value: unknown) {
  return String(value ?? "").replace(/[<>&'"]/g, (character) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", "'": "&apos;", '"': "&quot;" })[character] || character);
}

function coordinatesToKml(geometry: Record<string, unknown>) {
  const type = String(geometry.type || "");
  const coordinates = geometry.coordinates as unknown;
  if (type === "Point" && Array.isArray(coordinates)) return `<Point><coordinates>${coordinates.join(",")}</coordinates></Point>`;
  if (type === "LineString" && Array.isArray(coordinates)) return `<LineString><tessellate>1</tessellate><coordinates>${coordinates.map((point) => (point as number[]).join(",")).join(" ")}</coordinates></LineString>`;
  if (type === "Polygon" && Array.isArray(coordinates)) return `<Polygon><outerBoundaryIs><LinearRing><coordinates>${(coordinates[0] as number[][]).map((point) => point.join(",")).join(" ")}</coordinates></LinearRing></outerBoundaryIs></Polygon>`;
  return "";
}

function downloadKml(data: GeoJsonObject) {
  const features = data.type === "FeatureCollection" ? data.features : data.type === "Feature" ? [data] : [{ type: "Feature" as const, properties: {}, geometry: data }];
  const placemarks = features.map((feature, index) => {
    const properties = feature.properties || {};
    const name = properties.name || properties.id || `Elemento ${index + 1}`;
    return `<Placemark><name>${escapeXml(name)}</name>${feature.geometry ? coordinatesToKml(feature.geometry as unknown as Record<string, unknown>) : ""}</Placemark>`;
  }).join("");
  const kml = `<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Modelo eléctrico</name>${placemarks}</Document></kml>`;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([kml], { type: "application/vnd.google-earth.kml+xml" }));
  link.download = "modelo-electrico.kml";
  link.click();
  URL.revokeObjectURL(link.href);
}

export function MapViewer({ data }: { data: GeoJsonObject | null }) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!container.current || !data) return;
    let disposed = false;
    let destroy = () => undefined;
    void import("leaflet").then((L) => {
      if (disposed || !container.current) return;
      const map = L.map(container.current).setView([-3.75, -73.25], 11);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors', maxZoom: 19 }).addTo(map);
      const layer = L.geoJSON(data, { style: { color: "#678521", weight: 4 }, pointToLayer: (_feature, latlng) => L.circleMarker(latlng, { radius: 6, color: "#12231f", fillColor: "#c8ff3d", fillOpacity: 1 }) }).addTo(map);
      const bounds = layer.getBounds();
      if (bounds.isValid()) map.fitBounds(bounds.pad(0.12));
      destroy = () => map.remove();
    });
    return () => { disposed = true; destroy(); };
  }, [data]);
  if (!data) return <section className="map-empty"><strong>Vista geográfica</strong><span>Cargue un GeoJSON para visualizar el modelo eléctrico.</span></section>;
  return <section className="map-panel"><div className="map-actions"><div><strong>Modelo eléctrico georreferenciado</strong><span>Leaflet + OpenStreetMap</span></div><button type="button" onClick={() => downloadKml(data)}>Exportar KML para Google Earth</button></div><div ref={container} className="map-canvas" /></section>;
}
