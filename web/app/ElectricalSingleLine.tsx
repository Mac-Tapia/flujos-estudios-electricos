"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Feature, GeoJsonObject, Geometry } from "geojson";

type NodePosition = { x: number; y: number };
type Branch = { id: string; from: string; to: string; properties: Record<string, unknown> };
type Feeder = { id: string; source_node: string; color: string };
type ExtendedGeoJson = GeoJsonObject & { feeders?: Feeder[] };
function feederCode(id: string) { return id.split("_").at(-1) || id; }

function collection(data: GeoJsonObject | null): Feature<Geometry>[] {
  if (!data) return [];
  if (data.type === "FeatureCollection") return data.features as Feature<Geometry>[];
  return data.type === "Feature" ? [data as Feature<Geometry>] : [];
}

export function ElectricalSingleLine({ data }: { data: GeoJsonObject | null }) {
  const panel = useRef<HTMLElement>(null);
  const features = useMemo(() => collection(data), [data]);
  const feeders = useMemo(() => [...((data as ExtendedGeoJson | null)?.feeders || [])].sort((a, b) => feederCode(a.id).localeCompare(feederCode(b.id), undefined, { numeric: true })), [data]);
  const nodes = useMemo(() => new Map(features.filter((item) => item.geometry?.type === "Point").map((item) => [String(item.properties?.id || item.id), item])), [features]);
  const branches = useMemo<Branch[]>(() => features.filter((item) => item.geometry?.type === "LineString").map((item, index) => ({ id: String(item.properties?.id || item.id || `L${index + 1}`), from: String(item.properties?.from_bus || ""), to: String(item.properties?.to_bus || ""), properties: (item.properties || {}) as Record<string, unknown> })).filter((item) => nodes.has(item.from) && nodes.has(item.to)), [features, nodes]);
  const equipmentByBus = useMemo(() => {
    const result = new Map<string, Feature<Geometry>[]>()
    for (const feature of features) {
      const type = String(feature.properties?.element_type || "");
      const bus = String(feature.properties?.bus || "");
      if (bus && (type === "load" || (type === "distribution_transformer" && feature.properties?.inferred !== true))) result.set(bus, [...(result.get(bus) || []), feature]);
    }
    return result;
  }, [features]);
  const [feederId, setFeederId] = useState("");
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragStart, setDragStart] = useState<{ x: number; y: number; panX: number; panY: number } | null>(null);
  const [manual, setManual] = useState<Record<string, NodePosition>>({});
  const [selected, setSelected] = useState("");
  const [, setEditRevision] = useState(0);
  useEffect(() => {
    if ((!feederId || !feeders.some((item) => item.id === feederId)) && feeders.length) setFeederId(feeders[0].id);
  }, [feederId, feeders]);
  const activeFeeder = feeders.find((item) => item.id === feederId);
  const root = activeFeeder?.source_node || "";
  const feederBranches = useMemo(() => branches.filter((item) => String(item.properties.feeder_id || "") === feederId && item.properties.network_role !== "tie"), [branches, feederId]);
  const feederAdjacency = useMemo(() => {
    const graph = new Map<string, Array<{ node: string; branch: Branch }>>();
    for (const branch of feederBranches) {
      graph.set(branch.from, [...(graph.get(branch.from) || []), { node: branch.to, branch }]);
      graph.set(branch.to, [...(graph.get(branch.to) || []), { node: branch.from, branch }]);
    }
    return graph;
  }, [feederBranches]);

  const schematic = useMemo(() => {
    if (!root) return { positions: new Map<string, NodePosition>(), branches: [] as Branch[] };
    const depth = new Map([[root, 0]]), queue = [root], used = new Set<string>(), selected: Branch[] = [];
    while (queue.length) {
      const current = queue.shift()!;
      for (const edge of feederAdjacency.get(current) || []) {
        if (!used.has(edge.branch.id)) { used.add(edge.branch.id); selected.push(edge.branch); }
        if (!depth.has(edge.node)) { depth.set(edge.node, depth.get(current)! + 1); queue.push(edge.node); }
      }
    }
    const levels = new Map<number, string[]>();
    for (const [id, level] of depth) levels.set(level, [...(levels.get(level) || []), id]);
    const positions = new Map<string, NodePosition>();
    for (const [level, identifiers] of levels) identifiers.sort().forEach((id, index) => positions.set(id, { x: 90 + level * 130, y: 70 + index * 44 }));
    return { positions, branches: selected };
  }, [root, feederAdjacency]);
  const position = (id: string) => manual[id] || schematic.positions.get(id);
  const selectedProperties = selected
    ? ((nodes.get(selected)?.properties || branches.find((item) => item.id === selected)?.properties) as Record<string, unknown> | undefined)
    : undefined;
  const updateSelected = (key: string, value: unknown) => {
    if (!selectedProperties) return;
    selectedProperties[key] = value;
    setEditRevision((value_) => value_ + 1);
  };
  const openFeeder = (id: string) => {
    setFeederId(id);
    setManual({});
    setSelected("");
    setZoom(1);
    setPan({ x: 0, y: 0 });
    setDragStart(null);
  };
  // El viewport representa una hoja/pantalla de trabajo, no la extensión
  // completa del alimentador. Así las barras mantienen una escala legible y
  // el usuario recorre el esquema mediante pan/zoom como en una herramienta CAD.
  const viewWidth = 1600 / zoom, viewHeight = 850 / zoom;

  if (!data) return <section className="map-empty"><strong>Diagrama unifilar</strong><span>Cargue el modelo para construir el esquema eléctrico.</span></section>;
  return <section ref={panel} className="sld-panel electrical-sld">
    <div className="sld-toolbar"><div><strong>Diagramas unifilares por alimentador ({feeders.length})</strong><span>Existe un diagrama independiente por cada alimentador del mapa, con el mismo identificador y color</span></div><div><label>Diagrama activo <select value={feederId} onChange={(event) => openFeeder(event.target.value)}>{feeders.map((item) => <option key={item.id} value={item.id}>{feederCode(item.id)} · {item.id}</option>)}</select></label></div></div>
    <details className="sld-feeder-browser"><summary>Seleccionar entre los {feeders.length} diagramas unifilares</summary><div className="sld-feeder-catalog" role="tablist" aria-label="Diagramas unifilares disponibles">{feeders.map((item, index) => <button role="tab" aria-selected={item.id === feederId} className={item.id === feederId ? "active" : ""} key={item.id} type="button" onClick={() => openFeeder(item.id)}><i style={{ backgroundColor: item.color }} /><span>{String(index + 1).padStart(2, "0")}</span><b>{feederCode(item.id)} · {item.id}</b></button>)}</div></details>
    <div className="sld-active-feeder"><i style={{ backgroundColor: activeFeeder?.color }} /><strong>{feederId}</strong><span>Subestación/fuente: {root}</span></div>
    <div className="sld-editor-tools"><button type="button" onClick={() => panel.current?.requestFullscreen()}>Pantalla completa</button><button type="button" onClick={() => setZoom((value) => Math.min(8, value * 1.35))}>Zoom +</button><button type="button" onClick={() => setZoom((value) => Math.max(.25, value / 1.35))}>Zoom −</button><button type="button" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }}>Vista legible (100 %)</button><button type="button" onClick={() => { const feederFeatures=features.filter((item) => String(item.properties?.feeder_id || "") === feederId); const link=document.createElement("a"); link.href=URL.createObjectURL(new Blob([JSON.stringify({ feeder_id: feederId, source_node: root, positions: manual, features: feederFeatures }, null, 2)], {type:"application/json"})); link.download=`unifilar-${feederId}.json`; link.click(); URL.revokeObjectURL(link.href); }}>Guardar edición</button><span>Escala {Math.round(zoom * 100)} % · {schematic.positions.size.toLocaleString()} barras · {schematic.branches.length.toLocaleString()} ramas</span></div>
    {selectedProperties ? <div className="sld-inline-properties"><strong>Elemento: {selected}</strong><label>Nombre <input value={String(selectedProperties.name || selected)} onChange={(event) => updateSelected("name", event.target.value)} /></label><label><input type="checkbox" checked={selectedProperties.in_service !== false} onChange={(event) => updateSelected("in_service", event.target.checked)} /> En servicio</label><button type="button" onClick={() => setSelected("")}>Cerrar</button></div> : <p className="sld-hint">Seleccione una barra o tramo para editar sus propiedades; arrastre las barras para reorganizar el plano.</p>}
    <svg className="sld-canvas" viewBox={`${-pan.x} ${-pan.y} ${viewWidth} ${viewHeight}`} onWheel={(event) => { event.preventDefault(); setZoom((value) => Math.min(8, Math.max(.25, value * (event.deltaY < 0 ? 1.12 : .89)))); }} onPointerDown={(event) => { if (event.target === event.currentTarget || (event.target as SVGElement).tagName === "rect") { event.currentTarget.setPointerCapture(event.pointerId); setDragStart({ x: event.clientX, y: event.clientY, panX: pan.x, panY: pan.y }); } }} onPointerMove={(event) => { if (dragStart && event.currentTarget.hasPointerCapture(event.pointerId)) setPan({ x: dragStart.panX + (event.clientX - dragStart.x) / zoom, y: dragStart.panY + (event.clientY - dragStart.y) / zoom }); }} onPointerUp={() => setDragStart(null)}>
      <rect x={-pan.x} y={-pan.y} width={viewWidth} height={viewHeight} fill="#fbfcf9" />
      {schematic.branches.map((branch) => { const from = position(branch.from), to = position(branch.to); return from && to ? <path className={selected === branch.id ? "sld-selected" : ""} onClick={(event) => { event.stopPropagation(); setSelected(branch.id); }} key={branch.id} d={`M ${from.x} ${from.y} H ${(from.x + to.x) / 2} V ${to.y} H ${to.x}`} fill="none" stroke={String(branch.properties.feeder_color || activeFeeder?.color || "#455a64")} strokeWidth="3" opacity={branch.properties.in_service === false ? .25 : 1} strokeDasharray={branch.properties.in_service === false ? "8 6" : undefined}><title>{branch.id} · {feederId}</title></path> : null; })}
      {[...schematic.positions.keys()].map((id) => { const point = position(id)!; const properties = nodes.get(id)?.properties; const source = id === root; const color = String(properties?.feeder_color || activeFeeder?.color || "#1565c0"); return <g className={selected === id ? "sld-selected" : ""} key={id} transform={`translate(${point.x} ${point.y})`} onClick={(event) => { event.stopPropagation(); setSelected(id); }} onPointerDown={(event) => { event.stopPropagation(); event.currentTarget.setPointerCapture(event.pointerId); }} onPointerMove={(event) => { if (!event.currentTarget.hasPointerCapture(event.pointerId)) return; const svg = event.currentTarget.ownerSVGElement!.getBoundingClientRect(); setManual((current) => ({ ...current, [id]: { x: -pan.x + (event.clientX - svg.left) * viewWidth / svg.width, y: -pan.y + (event.clientY - svg.top) * viewHeight / svg.height } })); }}><line x1="-18" x2="18" stroke={color} strokeWidth={source ? "9" : "6"} /><circle r="5" fill={source ? "#fff" : color} stroke="#12231f" /><title>{id} · {feederId}{source ? " · Subestación/fuente" : " · Barra editable"}</title></g>; })}
      {[...equipmentByBus].flatMap(([bus, equipment]) => { const point = position(bus); if (!point) return []; return equipment.map((feature, index) => { const type = String(feature.properties?.element_type); const color = String(feature.properties?.feeder_color || "#455a64"); const y = point.y + 18 + index * 18; return type === "load" ? <g key={String(feature.id)} stroke={color} fill="white" strokeWidth="2"><line x1={point.x} y1={point.y} x2={point.x} y2={y} /><path d={`M ${point.x - 7} ${y} L ${point.x + 7} ${y} L ${point.x} ${y + 13} Z`}><title>{String(feature.properties?.name)} · {String(feature.properties?.connected_kva)} kVA</title></path></g> : <g key={String(feature.id)} stroke={color} fill="white" strokeWidth="2"><circle cx={point.x - 6} cy={y} r="8" /><circle cx={point.x + 6} cy={y} r="8" /><title>{String(feature.properties?.name)} · {String(feature.properties?.sn_kva)} kVA · inferido</title></g>; }); })}
    </svg>
  </section>;
}
