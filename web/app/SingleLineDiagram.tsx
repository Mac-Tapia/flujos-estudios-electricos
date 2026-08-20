"use client";

import type { Feature, GeoJsonProperties, GeoJsonObject, Geometry, Position } from "geojson";

type Bounds = { minX: number; minY: number; maxX: number; maxY: number };

function positions(geometry: Geometry | null): Position[] {
  if (!geometry) return [];
  if (geometry.type === "Point") return [geometry.coordinates];
  if (geometry.type === "LineString" || geometry.type === "MultiPoint") return geometry.coordinates;
  if (geometry.type === "Polygon" || geometry.type === "MultiLineString") return geometry.coordinates.flat();
  if (geometry.type === "MultiPolygon") return geometry.coordinates.flat(2);
  if (geometry.type === "GeometryCollection") return geometry.geometries.flatMap(positions);
  return [];
}

function features(data: GeoJsonObject): Feature<Geometry, GeoJsonProperties>[] {
  if (data.type === "FeatureCollection") return data.features as Feature<Geometry, GeoJsonProperties>[];
  if (data.type === "Feature") return [data as Feature<Geometry, GeoJsonProperties>];
  return [{ type: "Feature", properties: {}, geometry: data as Geometry }];
}

function elementType(properties: GeoJsonProperties) {
  return String(properties?.element_type || properties?.asset_type || properties?.type || properties?.class || "bus").toLowerCase();
}

function voltageColor(properties: GeoJsonProperties) {
  const kv = Number(properties?.nominal_kv || properties?.kv || properties?.vn_kv || 0);
  if (kv >= 138) return "#d32f2f";
  if (kv >= 60) return "#ef6c00";
  if (kv >= 20) return "#1565c0";
  if (kv > 1) return "#00897b";
  return "#455a64";
}

function pointSymbol(feature: Feature<Geometry, GeoJsonProperties>, x: number, y: number) {
  const properties = feature.properties;
  const type = elementType(properties);
  const color = voltageColor(properties);
  const key = String(feature.id || properties?.id || properties?.name || `${x}-${y}`);
  const label = String(properties?.name || properties?.id || properties?.bus || "");
  let symbol;
  if (type.includes("transform") || type.includes("trafo")) {
    symbol = <g><circle cx={x - 7} cy={y} r="10" /><circle cx={x + 7} cy={y} r="10" /></g>;
  } else if (type.includes("load") || type.includes("carga")) {
    symbol = <path d={`M ${x - 10} ${y - 8} L ${x + 10} ${y - 8} L ${x} ${y + 12} Z`} />;
  } else if (type.includes("gen") || type.includes("source") || type.includes("fuente")) {
    symbol = <g><circle cx={x} cy={y} r="13" /><text x={x} y={y + 5} textAnchor="middle">G</text></g>;
  } else if (type.includes("switch") || type.includes("breaker") || type.includes("interrupt")) {
    symbol = <g><circle cx={x - 9} cy={y} r="3" /><circle cx={x + 9} cy={y} r="3" /><path d={`M ${x - 6} ${y - 2} L ${x + 6} ${y - 10}`} /></g>;
  } else {
    symbol = <line x1={x - 18} y1={y} x2={x + 18} y2={y} strokeWidth="6" />;
  }
  return <g key={key} className="sld-element" stroke={color} fill="white" strokeWidth="2.5">{symbol}{label && <text className="sld-label" x={x + 18} y={y - 12} stroke="none" fill="#12231f">{label}</text>}</g>;
}

export function SingleLineDiagram({ data }: { data: GeoJsonObject }) {
  const items = features(data);
  const all = items.flatMap((feature) => positions(feature.geometry));
  const bounds: Bounds = all.reduce((result, coordinate) => ({ minX: Math.min(result.minX, coordinate[0]), minY: Math.min(result.minY, coordinate[1]), maxX: Math.max(result.maxX, coordinate[0]), maxY: Math.max(result.maxY, coordinate[1]) }), { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity });
  const width = 1000;
  const height = 600;
  const project = (coordinate: Position) => {
    const rangeX = Math.max(bounds.maxX - bounds.minX, 0.000001);
    const rangeY = Math.max(bounds.maxY - bounds.minY, 0.000001);
    return [60 + ((coordinate[0] - bounds.minX) / rangeX) * (width - 120), 50 + (1 - (coordinate[1] - bounds.minY) / rangeY) * (height - 100)];
  };
  return <section className="sld-panel"><div className="sld-toolbar"><div><strong>Diagrama unifilar</strong><span>Topología y simbología eléctrica</span></div><div className="sld-legend"><i className="hv" /> AT <i className="mv" /> MT <i className="lv" /> BT</div></div><svg className="sld-canvas" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Diagrama unifilar del modelo eléctrico"><defs><pattern id="sld-grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M 24 0 L 0 0 0 24" fill="none" stroke="#e8ece6" strokeWidth="1" /></pattern></defs><rect width="100%" height="100%" fill="url(#sld-grid)" />{items.map((feature, index) => {
    const coords = positions(feature.geometry);
    if (!coords.length) return null;
    if (feature.geometry?.type === "Point") {
      const [x, y] = project(coords[0]);
      return pointSymbol(feature, x, y);
    }
    const path = coords.map((coordinate, pointIndex) => { const [x, y] = project(coordinate); return `${pointIndex ? "L" : "M"} ${x} ${y}`; }).join(" ");
    return <path key={String(feature.id || index)} d={path} fill="none" stroke={voltageColor(feature.properties)} strokeWidth="4" strokeLinecap="round" />;
  })}</svg></section>;
}
