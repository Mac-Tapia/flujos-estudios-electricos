"use client";

import { useEffect, useRef, useState } from "react";
import type { Feature, FeatureCollection, GeoJsonProperties, GeoJsonObject, Geometry, Position } from "geojson";

type Bounds = { minX: number; minY: number; maxX: number; maxY: number };

const EQUIPMENT_TOOLS = [
  ["select", "Seleccionar", 0], ["bus", "Barra", 1], ["external_grid", "Red externa", 1],
  ["line", "Línea", 2], ["cable", "Cable", 2], ["transformer", "Trafo 2D", 2],
  ["transformer_3w", "Trafo 3D", 2], ["transformer_4w", "Trafo 4D", 2],
  ["transformer_compensating", "Trafo compensación", 2], ["converter", "Conversor AC/DC", 2],
  ["load", "Carga", 1], ["motor", "Motor", 1], ["generator", "Generador", 1],
  ["pv", "Fotovoltaico", 1], ["wind", "Eólico", 1], ["storage", "Batería", 1],
  ["capacitor", "Capacitor", 1], ["reactor", "Reactor", 1], ["svc", "SVC/STATCOM", 1],
  ["switch", "Interruptor", 1], ["disconnector", "Seccionador", 1], ["fuse", "Fusible", 1],
  ["recloser", "Reconectador", 1], ["ct", "Transformador I", 1], ["vt", "Transformador V", 1],
  ["relay", "Relé", 1], ["meter", "Medidor", 1], ["ground", "Tierra", 1],
] as const;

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

function resultColor(properties: GeoJsonProperties) {
  const status = properties?.compliance_status;
  if (status === "violation") return "#d32f2f";
  if (status === "preventive") return "#f39c12";
  if (status === "compliant") return "#2e7d32";
  return voltageColor(properties);
}

function pointSymbol(feature: Feature<Geometry, GeoJsonProperties>, x: number, y: number, showLabel: boolean) {
  const properties = feature.properties;
  const type = elementType(properties);
  const color = resultColor(properties);
  const key = String(feature.id || properties?.id || properties?.name || `${x}-${y}`);
  const name = String(properties?.name || properties?.id || properties?.bus || "");
  const voltage = Number(properties?.voltage_pu);
  const label = showLabel ? `${name}${Number.isFinite(voltage) ? ` · ${voltage.toFixed(3)} pu` : ""}` : "";
  let symbol;
  if (type.includes("convert") || type.includes("vsc")) {
    symbol = <g><rect x={x - 16} y={y - 12} width="32" height="24" rx="3" /><path d={`M ${x - 11} ${y + 3} Q ${x - 6} ${y - 6} ${x - 1} ${y + 3} T ${x + 9} ${y + 3}`} /><path d={`M ${x - 11} ${y + 8} L ${x + 11} ${y + 8}`} /></g>;
  } else if (type.includes("transform") || type.includes("trafo")) {
    symbol = <g><circle cx={x - 7} cy={y} r="10" /><circle cx={x + 7} cy={y} r="10" /></g>;
  } else if (type.includes("capacitor")) {
    symbol = <g><path d={`M ${x - 10} ${y - 5} L ${x + 10} ${y - 5} M ${x - 10} ${y + 5} L ${x + 10} ${y + 5}`} /></g>;
  } else if (type.includes("reactor")) {
    symbol = <path d={`M ${x - 14} ${y} q 5 -10 10 0 t 10 0 t 10 0`} fill="none" />;
  } else if (type.includes("storage") || type.includes("battery")) {
    symbol = <g><rect x={x - 15} y={y - 11} width="30" height="22" /><path d={`M ${x - 7} ${y - 3} L ${x + 7} ${y - 3} M ${x} ${y - 8} L ${x} ${y + 2} M ${x - 7} ${y + 6} L ${x + 7} ${y + 6}`} /></g>;
  } else if (type.includes("pv") || type.includes("solar")) {
    symbol = <g><rect x={x - 15} y={y - 10} width="30" height="20" /><path d={`M ${x - 5} ${y - 10} L ${x - 5} ${y + 10} M ${x + 5} ${y - 10} L ${x + 5} ${y + 10} M ${x - 15} ${y} L ${x + 15} ${y}`} /></g>;
  } else if (type.includes("load") || type.includes("carga")) {
    symbol = <path d={`M ${x - 10} ${y - 8} L ${x + 10} ${y - 8} L ${x} ${y + 12} Z`} />;
  } else if (type.includes("motor")) {
    symbol = <g><circle cx={x} cy={y} r="13" /><text x={x} y={y + 5} textAnchor="middle">M</text></g>;
  } else if (type.includes("gen") || type.includes("source") || type.includes("fuente") || type.includes("wind")) {
    symbol = <g><circle cx={x} cy={y} r="13" /><text x={x} y={y + 5} textAnchor="middle">G</text></g>;
  } else if (type.includes("fuse")) {
    symbol = <g><line x1={x - 16} y1={y} x2={x - 8} y2={y} /><rect x={x - 8} y={y - 4} width="16" height="8" /><line x1={x + 8} y1={y} x2={x + 16} y2={y} /></g>;
  } else if (type.includes("relay") || type.includes("meter")) {
    symbol = <g><circle cx={x} cy={y} r="13" /><text x={x} y={y + 4} textAnchor="middle">{type.includes("relay") ? "R" : "V/I"}</text></g>;
  } else if (type.includes("ground") || type.includes("tierra")) {
    symbol = <path d={`M ${x} ${y - 14} L ${x} ${y} M ${x - 12} ${y} L ${x + 12} ${y} M ${x - 8} ${y + 5} L ${x + 8} ${y + 5} M ${x - 4} ${y + 10} L ${x + 4} ${y + 10}`} />;
  } else if (type.includes("switch") || type.includes("breaker") || type.includes("interrupt") || type.includes("disconnect") || type.includes("recloser")) {
    symbol = <g><circle cx={x - 9} cy={y} r="3" /><circle cx={x + 9} cy={y} r="3" /><path d={`M ${x - 6} ${y - 2} L ${x + 6} ${y - 10}`} /></g>;
  } else {
    symbol = <line x1={x - 18} y1={y} x2={x + 18} y2={y} strokeWidth="6" />;
  }
  return <g key={key} className="sld-element" stroke={color} fill="white" strokeWidth="2.5"><title>{name}{Number.isFinite(voltage) ? ` — ${voltage.toFixed(4)} pu` : ""}</title>{symbol}{label && <text className="sld-label" x={x + 18} y={y - 12} stroke="none" fill="#12231f">{label}</text>}</g>;
}

function branchSymbol(type: string, properties: GeoJsonProperties, x: number, y: number, color: string) {
  if (type.includes("convert") || type.includes("vsc")) return <g className="sld-branch-symbol" stroke={color} fill="white" strokeWidth="2.5"><rect x={x - 17} y={y - 13} width="34" height="26" rx="3" /><path d={`M ${x - 11} ${y - 3} Q ${x - 6} ${y - 11} ${x - 1} ${y - 3} T ${x + 9} ${y - 3}`} /><path d={`M ${x - 11} ${y + 7} L ${x + 11} ${y + 7}`} /></g>;
  if (type.includes("transform") || type.includes("trafo")) {
    const count = Math.max(2, Math.min(4, Number(properties?.winding_count || (type.includes("4w") ? 4 : type.includes("3w") ? 3 : 2))));
    const centers = count === 2 ? [[x - 8, y], [x + 8, y]] : count === 3 ? [[x, y - 8], [x - 8, y + 6], [x + 8, y + 6]] : [[x - 8, y - 7], [x + 8, y - 7], [x - 8, y + 7], [x + 8, y + 7]];
    return <g className="sld-branch-symbol" stroke={color} fill="white" strokeWidth="2.5">{centers.map((center, index) => <circle key={index} cx={center[0]} cy={center[1]} r="10" />)}{properties?.compensation_winding && <path d={`M ${x - 7} ${y + 17} L ${x + 7} ${y + 17} L ${x} ${y + 5} Z`} fill="none"><title>Devanado de compensación</title></path>}</g>;
  }
  return null;
}

export function SingleLineDiagram({ data }: { data: GeoJsonObject }) {
  const panel = useRef<HTMLElement>(null);
  const [items, setItems] = useState(() => features(data));
  const [tool, setTool] = useState("select");
  const [selected, setSelected] = useState<number | null>(null);
  const [lineStart, setLineStart] = useState<Position | null>(null);
  const [zoom, setZoom] = useState(1);
  useEffect(() => { setItems(features(data)); setSelected(null); }, [data]);
  const indexedItems = items.map((feature, index) => [feature, index] as const);
  const renderItems = items.length <= 6000 ? indexedItems : [
    ...indexedItems.filter(([feature]) => feature.geometry?.type !== "Point").slice(0, 5750),
    ...indexedItems.filter(([feature]) => feature.geometry?.type === "Point").slice(0, 250),
  ];
  const all = items.flatMap((feature) => positions(feature.geometry));
  const bounds: Bounds = all.length ? all.reduce((result, coordinate) => ({ minX: Math.min(result.minX, coordinate[0]), minY: Math.min(result.minY, coordinate[1]), maxX: Math.max(result.maxX, coordinate[0]), maxY: Math.max(result.maxY, coordinate[1]) }), { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity }) : { minX: -0.01, minY: -0.01, maxX: 0.01, maxY: 0.01 };
  const width = 1200;
  const height = 800;
  const viewWidth = width / zoom;
  const viewHeight = height / zoom;
  const viewX = (width - viewWidth) / 2;
  const viewY = (height - viewHeight) / 2;
  const middleLatitude = (bounds.minY + bounds.maxY) / 2;
  const longitudeFactor = Math.cos((middleLatitude * Math.PI) / 180);
  const metricBounds = { minX: bounds.minX * longitudeFactor, maxX: bounds.maxX * longitudeFactor, minY: bounds.minY, maxY: bounds.maxY };
  const rangeX = Math.max(metricBounds.maxX - metricBounds.minX, 0.000001);
  const rangeY = Math.max(metricBounds.maxY - metricBounds.minY, 0.000001);
  const scale = Math.min((width - 120) / rangeX, (height - 100) / rangeY);
  const drawingWidth = rangeX * scale;
  const drawingHeight = rangeY * scale;
  const project = (coordinate: Position) => {
    const x = coordinate[0] * longitudeFactor;
    return [(width - drawingWidth) / 2 + (x - metricBounds.minX) * scale, (height - drawingHeight) / 2 + (metricBounds.maxY - coordinate[1]) * scale];
  };
  const inverseProject = (x: number, y: number): Position => [((x - (width - drawingWidth) / 2) / scale + metricBounds.minX) / longitudeFactor, metricBounds.maxY - (y - (height - drawingHeight) / 2) / scale];
  const pointerPosition = (event: React.PointerEvent<SVGSVGElement>): Position => {
    const rectangle = event.currentTarget.getBoundingClientRect();
    return inverseProject(viewX + (event.clientX - rectangle.left) * viewWidth / rectangle.width, viewY + (event.clientY - rectangle.top) * viewHeight / rectangle.height);
  };
  const addAt = (coordinate: Position) => {
    if (tool === "select") return;
    const definition = EQUIPMENT_TOOLS.find(([value]) => value === tool);
    if (definition?.[2] === 2) {
      if (!lineStart) { setLineStart(coordinate); return; }
      const windingCount = tool === "transformer_4w" ? 4 : tool === "transformer_3w" || tool === "transformer_compensating" ? 3 : tool === "transformer" ? 2 : undefined;
      setItems((current) => [...current, { type: "Feature", id: crypto.randomUUID(), properties: { id: `${tool.toUpperCase()}-${current.length + 1}`, element_type: tool, winding_count: windingCount, compensation_winding: tool === "transformer_compensating" }, geometry: { type: "LineString", coordinates: [lineStart, coordinate] } }]);
      setLineStart(null);
      return;
    }
    setItems((current) => [...current, { type: "Feature", id: crypto.randomUUID(), properties: { id: `${tool.toUpperCase()}-${current.length + 1}`, element_type: tool, nominal_kv: 22.9 }, geometry: { type: "Point", coordinates: coordinate } }]);
  };
  const updateProperty = (name: string, value: string) => setItems((current) => current.map((feature, index) => index === selected ? { ...feature, properties: { ...feature.properties, [name]: name === "nominal_kv" ? Number(value) : value } } : feature));
  const moveLinkedCoordinate = (origin: Position, destination: Position) => setItems((current) => current.map((feature) => {
    if (feature.geometry?.type === "Point" && feature.geometry.coordinates[0] === origin[0] && feature.geometry.coordinates[1] === origin[1]) return { ...feature, geometry: { ...feature.geometry, coordinates: destination } };
    if (feature.geometry?.type === "LineString") return { ...feature, geometry: { ...feature.geometry, coordinates: feature.geometry.coordinates.map((coordinate) => coordinate[0] === origin[0] && coordinate[1] === origin[1] ? destination : coordinate) } };
    return feature;
  }));
  const download = () => {
    const payload: FeatureCollection = { type: "FeatureCollection", features: items };
    const anchor = document.createElement("a");
    anchor.href = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: "application/geo+json" }));
    anchor.download = "red-editada.geojson";
    anchor.click();
    URL.revokeObjectURL(anchor.href);
  };
  const chosen = selected === null ? null : items[selected];
  return <section ref={panel} className="sld-panel"><div className="sld-toolbar"><div><strong>Editor geográfico del modelo eléctrico</strong><span>Misma topología y coordenadas del mapa · edición vinculada de nodos y tramos</span></div><div className="sld-result-legend"><span>● Conforme</span><span>● Preventivo</span><span>● Incumplimiento</span></div></div><div className="sld-editor-tools" role="toolbar" aria-label="Herramientas del diagrama"><button type="button" onClick={() => panel.current?.requestFullscreen()}>Pantalla completa</button><button type="button" onClick={() => setZoom((value) => Math.min(8, value * 1.5))}>Zoom +</button><button type="button" onClick={() => setZoom((value) => Math.max(0.5, value / 1.5))}>Zoom −</button><button type="button" onClick={() => setZoom(1)}>Ajustar ({Math.round(zoom * 100)} %)</button>{EQUIPMENT_TOOLS.map(([value,label]) => <button key={value} type="button" className={tool === value ? "active" : ""} onClick={() => { setTool(value); setLineStart(null); }}>{label}</button>)}<button type="button" onClick={download}>Exportar</button><button type="button" disabled={selected === null} onClick={() => { setItems((current) => current.filter((_, index) => index !== selected)); setSelected(null); }}>Eliminar</button></div>{items.length > renderItems.length && <p className="sld-hint">Vista editable optimizada: se muestran {renderItems.length.toLocaleString()} de {items.length.toLocaleString()} elementos, priorizando los tramos. El mapa y la exportación conservan el modelo completo.</p>}{lineStart && <p className="sld-hint">Seleccione el punto final del nuevo equipo.</p>}<div className="sld-editor-body"><svg className="sld-canvas" viewBox={`${viewX} ${viewY} ${viewWidth} ${viewHeight}`} role="img" aria-label="Diagrama geográfico editable" onPointerDown={(event) => { if (event.target === event.currentTarget || (event.target as SVGElement).tagName === "rect") addAt(pointerPosition(event)); }}><defs><pattern id="sld-grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M 24 0 L 0 0 0 24" fill="none" stroke="#e8ece6" strokeWidth="1" /></pattern></defs><rect x={viewX} y={viewY} width={viewWidth} height={viewHeight} fill="url(#sld-grid)" />{renderItems.map(([feature, index]) => {
    const coords = positions(feature.geometry);
    if (!coords.length) return null;
    if (feature.geometry?.type === "Point") {
      const [x, y] = project(coords[0]);
      const status = feature.properties?.compliance_status;
      return <g key={String(feature.id || index)} className={selected === index ? "sld-selected" : ""} onPointerDown={(event) => { event.stopPropagation(); setSelected(index); if (tool === "select") (event.currentTarget as SVGGElement).setPointerCapture(event.pointerId); }} onPointerMove={(event) => { if (tool !== "select" || !event.currentTarget.hasPointerCapture(event.pointerId)) return; const rectangle = event.currentTarget.ownerSVGElement!.getBoundingClientRect(); const coordinate = inverseProject(viewX + (event.clientX - rectangle.left) * viewWidth / rectangle.width, viewY + (event.clientY - rectangle.top) * viewHeight / rectangle.height); moveLinkedCoordinate(coords[0], coordinate); }}>{items.length > 6000 ? <circle cx={x} cy={y} r="4" fill={resultColor(feature.properties)} stroke="#12231f" strokeWidth="1" /> : pointSymbol(feature, x, y, items.length <= 150 || status === "violation" || status === "preventive")}</g>;
    }
    const path = coords.map((coordinate, pointIndex) => { const [x, y] = project(coordinate); return `${pointIndex ? "L" : "M"} ${x} ${y}`; }).join(" ");
    const loading = Number(feature.properties?.loading_percent);
    const type = elementType(feature.properties);
    const projected = coords.map(project);
    const middle = [projected.reduce((sum, point) => sum + point[0], 0) / projected.length, projected.reduce((sum, point) => sum + point[1], 0) / projected.length];
    return <g key={String(feature.id || index)} className={selected === index ? "sld-selected" : ""} onPointerDown={(event) => { event.stopPropagation(); setSelected(index); }}><path d={path} fill="none" stroke={resultColor(feature.properties)} strokeWidth={items.length > 6000 ? 2 : 4} strokeLinecap="round"><title>{String(feature.properties?.name || feature.properties?.id || "Línea")}{Number.isFinite(loading) ? ` — ${loading.toFixed(2)} %` : ""}</title></path>{branchSymbol(type, feature.properties, middle[0], middle[1], resultColor(feature.properties))}{selected === index && coords.map((coordinate, vertexIndex) => { const [vx, vy] = project(coordinate); return <circle key={vertexIndex} cx={vx} cy={vy} r="6" fill="#c8ff3d" stroke="#12231f" onPointerDown={(event) => { event.stopPropagation(); (event.currentTarget as SVGCircleElement).setPointerCapture(event.pointerId); }} onPointerMove={(event) => { if (!event.currentTarget.hasPointerCapture(event.pointerId)) return; const rectangle = event.currentTarget.ownerSVGElement!.getBoundingClientRect(); const destination = inverseProject(viewX + (event.clientX - rectangle.left) * viewWidth / rectangle.width, viewY + (event.clientY - rectangle.top) * viewHeight / rectangle.height); moveLinkedCoordinate(coordinate, destination); }} />; })}</g>;
  })}</svg>{chosen && <aside className="sld-properties"><strong>Propiedades</strong><label>Identificador<input value={String(chosen.properties?.id || "")} onChange={(event) => updateProperty("id", event.target.value)} /></label><label>Tipo<input value={elementType(chosen.properties)} onChange={(event) => updateProperty("element_type", event.target.value)} /></label><label>Tensión nominal (kV)<input type="number" value={Number(chosen.properties?.nominal_kv || chosen.properties?.kv || 0)} onChange={(event) => updateProperty("nominal_kv", event.target.value)} /></label><span>Edición local pendiente de guardar/exportar.</span></aside>}</div></section>;
}
