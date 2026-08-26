"use client";

import type { GeoJsonObject } from "geojson";
import { useEffect, useMemo, useRef, useState } from "react";
import { downloadDgs } from "./dgsExport";

type ExtendedGeoJson = GeoJsonObject & {
  normative?: { profile?: string; label?: string; voltage_min_pu?: number; voltage_max_pu?: number; loading_max_percent?: number };
  routing?: { routed_lines?: number; unrouted_lines?: number; preserved_dgs_routes?: number; source?: string; status?: string };
  feeders?: Array<{ id: string; source_node: string; color: string }>;
};

function complianceColor(status: unknown) {
  if (status === "violation") return "#d32f2f";
  if (status === "preventive") return "#f39c12";
  if (status === "compliant") return "#2e7d32";
  return "#6b7280";
}

function electricalColor(properties: Record<string, unknown>) {
  const compliance = complianceColor(properties.compliance_status);
  return properties.compliance_status && properties.compliance_status !== "no_result"
    ? compliance
    : String(properties.feeder_color || compliance);
}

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

function downloadGeoJson(data: GeoJsonObject) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/geo+json" }));
  link.download = "modelo-electrico-resultados.geojson";
  link.click();
  URL.revokeObjectURL(link.href);
}

type EditTool = "select" | "bus" | "line" | "transformer" | "load" | "delete";
function feederCode(id: string) { return id.split("_").at(-1) || id; }
function feederGroup(id: string) { return feederCode(id).replace(/\d+$/, ""); }
const ELECTRICAL_FIELDS: Record<string, Array<[string, string, string]>> = {
  bus: [["nominal_kv", "Tensión nominal", "kV"]],
  external_grid: [["nominal_kv", "Tensión nominal", "kV"], ["vm_pu", "Tensión de fuente", "pu"], ["angle_deg", "Ángulo", "°"]],
  line: [["length_km", "Longitud", "km"], ["r_ohm_per_km", "Resistencia R", "Ω/km"], ["x_ohm_per_km", "Reactancia X", "Ω/km"], ["c_nf_per_km", "Capacitancia", "nF/km"], ["max_current_ka", "Corriente máxima", "kA"]],
  load: [["p_mw", "Potencia activa", "MW"], ["q_mvar", "Potencia reactiva", "MVAr"], ["connected_kva", "Potencia conectada", "kVA"], ["power_factor", "Factor de potencia", "pu"]],
  distribution_transformer: [["sn_kva", "Potencia nominal", "kVA"], ["vn_hv_kv", "Tensión primaria", "kV"], ["vn_lv_kv", "Tensión secundaria", "kV"], ["vk_percent", "Impedancia uk", "%"], ["vkr_percent", "Componente resistiva", "%"]],
};

export function MapViewer({ data, editable = false, onChange, syncStatus }: { data: GeoJsonObject | null; editable?: boolean; onChange?: (data: GeoJsonObject) => void; syncStatus?: string }) {
  useEffect(() => { if (syncStatus) document.documentElement.dataset.mapSyncStatus = syncStatus; }, [syncStatus]);
  const container = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLElement>(null);
  const metadata = data as ExtendedGeoJson | null;
  const feeders = useMemo(() => [...(metadata?.feeders || [])].sort((a, b) => feederCode(a.id).localeCompare(feederCode(b.id), undefined, { numeric: true })), [metadata?.feeders]);
  const [hiddenFeeders, setHiddenFeeders] = useState<Set<string>>(new Set());
  const [showUnassigned, setShowUnassigned] = useState(false);
  const [showTies, setShowTies] = useState(false);
  const [tool, setTool] = useState<EditTool>("select");
  const [activeFeeder, setActiveFeederState] = useState("");
  const [lineStart, setLineStart] = useState<{ point: [number, number]; bus: string } | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [draft, setDraft] = useState<Record<string, string | boolean>>({});
  const [exportStatus, setExportStatus] = useState("");
  // Los listeners Leaflet viven más que un render React. Las referencias
  // permiten leer el estado actual sin reconstruir el mapa por cada clic.
  const toolRef = useRef(tool);
  const activeFeederRef = useRef(activeFeeder);
  const lineStartRef = useRef(lineStart);
  toolRef.current = tool;
  activeFeederRef.current = activeFeeder;
  lineStartRef.current = lineStart;
  const updateLineStart = (value: { point: [number, number]; bus: string } | null) => {
    lineStartRef.current = value;
    setLineStart(value);
  };
  const selectOnlyFeeder = (feederId: string) => {
    setActiveFeederState(feederId);
    setHiddenFeeders(new Set(feeders.filter((item) => item.id !== feederId).map((item) => item.id)));
    setShowUnassigned(false);
    setShowTies(false);
    setExportStatus("");
  };
  // Mantiene compatibilidad con los controles existentes: cambiar el
  // alimentador activo también cambia inmediatamente lo visible en el mapa.
  const setActiveFeeder = selectOnlyFeeder;
  useEffect(() => {
    if (!feeders.length || (activeFeeder && feeders.some((item) => item.id === activeFeeder))) return;
    const first = feeders[0].id;
    setActiveFeeder(first);
    setHiddenFeeders(new Set(feeders.slice(1).map((item) => item.id)));
    setShowUnassigned(false);
    setShowTies(false);
  }, [activeFeeder, feeders]);
  const commit = (change: (copy: any) => void) => {
    if (!data || data.type !== "FeatureCollection") return;
    const copy = structuredClone(data) as any;
    change(copy);
    copy.stage = "manually_edited_model";
    onChange?.(copy as GeoJsonObject);
  };
  const beginPropertyEdit = (feature: any) => {
    const properties = feature.properties || {};
    setSelectedId(String(properties.id || feature.id || ""));
    setDraft(Object.fromEntries(Object.entries(properties).map(([key, value]) => [key, typeof value === "boolean" ? value : String(value ?? "")])));
  };
  const selectedType = String(draft.element_type || "");
  const applyProperties = () => {
    if (!selectedId) return;
    const numeric = new Set((ELECTRICAL_FIELDS[selectedType] || []).map(([key]) => key));
    commit((copy) => {
      const target = copy.features.find((item: any) => String(item.properties?.id || item.id || "") === selectedId);
      if (!target) return;
      for (const [key, value] of Object.entries(draft)) target.properties[key] = numeric.has(key) && value !== "" ? Number(value) : value;
    });
  };
  const visibleData = useMemo(() => {
    if (!data || data.type !== "FeatureCollection") return data;
    const known = new Set(feeders.map((item) => item.id));
    return { ...data, features: data.features.filter((feature) => {
      if (feature.properties?.inferred === true) return false;
      if (feature.properties?.network_role === "tie") return showTies;
      const feederId = String(feature.properties?.feeder_id || "");
      if (!known.has(feederId)) return showUnassigned;
      return !hiddenFeeders.has(feederId);
    }) };
  }, [data, hiddenFeeders, feeders, showUnassigned, showTies]);
  const unassignedCount = useMemo(() => {
    if (!data || data.type !== "FeatureCollection") return 0;
    const known = new Set(feeders.map((item) => item.id));
    return data.features.filter((feature) => feature.properties?.inferred !== true && feature.properties?.network_role !== "tie" && !known.has(String(feature.properties?.feeder_id || ""))).length;
  }, [data, feeders]);
  const tieCount = data?.type === "FeatureCollection" ? data.features.filter((feature) => feature.properties?.network_role === "tie").length : 0;
  const exportVisibleFeeders = () => {
    if (!data) return;
    const feederIds = feeders.filter((item) => !hiddenFeeders.has(item.id)).map((item) => item.id);
    try {
      if (!feederIds.length) throw new Error("Seleccione al menos un alimentador");
      downloadDgs(data, feederIds.length === 1 ? `red-geografica-${feederCode(feederIds[0])}.dgs` : `red-geografica-${feederIds.length}-alimentadores.dgs`, { feederIds });
      setExportStatus(`${feederIds.length} alimentador(es) del mapa exportado(s) a DGS`);
    } catch (error) {
      setExportStatus(error instanceof Error ? error.message : "No se pudo exportar la red geográfica");
    }
  };
  const exportActiveFeeder = () => {
    if (!data || !activeFeeder) return;
    try {
      downloadDgs(data, `red-geografica-${feederCode(activeFeeder)}.dgs`, { feederIds: [activeFeeder] });
      setExportStatus(`Alimentador ${feederCode(activeFeeder)} exportado a DGS`);
    } catch (error) {
      setExportStatus(error instanceof Error ? error.message : "No se pudo exportar el alimentador");
    }
  };
  const exportCompleteMap = () => {
    if (!data) return;
    try {
      downloadDgs(data, "red-geografica-completa.dgs");
      setExportStatus("Toda la red cargada en el mapa fue exportada a DGS");
    } catch (error) {
      setExportStatus(error instanceof Error ? error.message : "No se pudo exportar la red completa");
    }
  };
  useEffect(() => {
    if (!container.current || !visibleData) return;
    let disposed = false;
    let destroy = () => undefined;
    void import("leaflet").then((L) => {
      if (disposed || !container.current) return;
      const canvasRenderer = L.canvas({ padding: 0.5 });
      // React puede reemplazar el mapa al cambiar de archivo, filtro o
      // herramienta. Desactivar las transiciones evita que Leaflet conserve
      // callbacks que intenten mover un panel ya desmontado (`_leaflet_pos`).
      const map = L.map(container.current, {
        preferCanvas: true,
        renderer: canvasRenderer,
        zoomAnimation: false,
        fadeAnimation: false,
        markerZoomAnimation: false,
        scrollWheelZoom: false,
      }).setView([-3.75, -73.25], 11, { animate: false });
      const editHandles = L.layerGroup().addTo(map);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors', maxZoom: 19 }).addTo(map);
      L.control.scale({ metric: true, imperial: false, position: "bottomleft" }).addTo(map);
      const layer = L.geoJSON(visibleData, {
        style: (feature) => {
          const properties = feature?.properties || {};
          const type = String(properties.element_type || "");
          return { color: type === "transformer" && properties.compliance_status === "no_result" ? "#8e44ad" : electricalColor(properties), weight: properties.network_role === "tie" ? 6 : type === "transformer" ? 5 : 4, dashArray: properties.network_role === "tie" ? "8 6" : undefined, opacity: 1 };
        },
        pointToLayer: (feature, latlng) => {
          const color = electricalColor(feature.properties || {});
          const type = String(feature.properties?.element_type || "");
          if (type === "distribution_transformer") return L.marker(latlng, { icon: L.divIcon({ className: "electrical-map-symbol transformer-symbol", html: `<span style="border-color:${color}"></span><span style="border-color:${color}"></span>`, iconSize: [28, 18], iconAnchor: [14, 14] }) });
          if (type === "load") return L.marker(latlng, { icon: L.divIcon({ className: "electrical-map-symbol load-symbol", html: `<span style="border-top-color:${color}"></span>`, iconSize: [18, 18], iconAnchor: [9, 1] }) });
          if (type === "external_grid") return L.circleMarker(latlng, { radius: 7, color: "#12231f", weight: 2, fillColor: color, fillOpacity: 1 });
          return L.circleMarker(latlng, { radius: 2, color: "#12231f", weight: 0.5, fillColor: color, fillOpacity: 0.75 });
        },
        onEachFeature: (feature, featureLayer) => {
          const properties = feature.properties || {};
          const rows = [properties.name || properties.id, properties.feeder_id ? `Alimentador: ${properties.feeder_id}` : "", properties.element_type ? `Tipo: ${properties.element_type}` : "", Number.isFinite(Number(properties.voltage_pu)) ? `Tensión ejecutada: ${Number(properties.voltage_pu).toFixed(4)} pu` : "", Number.isFinite(Number(properties.norm_voltage_min_pu)) ? `Límite: ${Number(properties.norm_voltage_min_pu).toFixed(3)}–${Number(properties.norm_voltage_max_pu).toFixed(3)} pu` : "", Number.isFinite(Number(properties.loading_percent)) ? `Cargabilidad ejecutada: ${Number(properties.loading_percent).toFixed(2)} %` : "", Number.isFinite(Number(properties.norm_loading_max_percent)) ? `Límite térmico: ${Number(properties.norm_loading_max_percent).toFixed(1)} %` : "", properties.compliance_status ? `Evaluación: ${properties.compliance_status}` : "", properties.routing_status ? `Ruta: ${properties.routing_status}` : "", properties.geometry_source ? `Geometría: ${properties.geometry_source}` : "", properties.norm_profile ? `Norma: ${properties.norm_profile}` : ""].filter(Boolean);
          featureLayer.bindPopup(rows.map(escapeXml).join("<br>"));
          if (editable) featureLayer.on("click", (clickEvent) => {
            L.DomEvent.stopPropagation(clickEvent.originalEvent);
            const featureId = String(feature.properties?.id || feature.id || "");
            if (toolRef.current === "delete") {
              commit((copy) => { copy.features = copy.features.filter((item: any) => String(item.properties?.id || item.id || "") !== featureId); });
              return;
            }
            if (toolRef.current !== "select") return;
            beginPropertyEdit(feature);
            editHandles.clearLayers();
            if (!feature.geometry) return;
            if (feature.geometry.type === "Point") {
              const original = [...feature.geometry.coordinates] as number[];
              const handle = L.marker([original[1], original[0]], { draggable: true, title: "Arrastre para mover el nodo" }).addTo(editHandles);
              handle.on("dragend", () => {
                const position = handle.getLatLng();
                commit((copy) => { const target=copy.features.find((item: any) => String(item.properties?.id || item.id || "") === featureId); if(target?.geometry?.type === "Point") target.geometry.coordinates=[position.lng,position.lat]; });
              });
            } else if (feature.geometry.type === "LineString") {
              const lineLayer = featureLayer as L.Polyline;
              feature.geometry.coordinates.forEach((coordinate, vertexIndex) => {
                const handle = L.circleMarker([coordinate[1], coordinate[0]], { radius: 6, color: "#12231f", weight: 2, fillColor: "#c8ff3d", fillOpacity: 1 }).addTo(editHandles);
                handle.on("mousedown", () => {
                  map.dragging.disable();
                  const move = (event: L.LeafletMouseEvent) => handle.setLatLng(event.latlng);
                  const finish = (event: L.LeafletMouseEvent) => {
                  const position = event.latlng;
                  commit((copy) => { const target=copy.features.find((item: any) => String(item.properties?.id || item.id || "") === featureId); if(target?.geometry?.type === "LineString") target.geometry.coordinates[vertexIndex]=[position.lng,position.lat]; });
                  map.off("mousemove", move);
                  map.off("mouseup", finish);
                  map.dragging.enable();
                  };
                  map.on("mousemove", move);
                  map.on("mouseup", finish);
                });
              });
            }
          });
        },
      }).addTo(map);
      if (editable) map.on("click", (event) => {
        const currentTool = toolRef.current;
        if (currentTool === "select" || currentTool === "delete") return;
        const point: [number, number] = [event.latlng.lng, event.latlng.lat];
        const currentFeeder = activeFeederRef.current;
        const feeder = feeders.find((item) => item.id === currentFeeder);
        const common = { feeder_id: currentFeeder || "manual", feeder_color: feeder?.color || "#455a64", manually_created: true, in_service: true, compliance_status: "no_result" };
        const candidates = visibleData.type === "FeatureCollection" ? visibleData.features.filter((item) => item.geometry?.type === "Point" && ["bus", "external_grid"].includes(String(item.properties?.element_type || ""))) : [];
        const nearest = candidates.reduce<{ id: string; point: [number, number]; distance: number } | null>((best, item) => {
          const coordinates = item.geometry!.coordinates as number[];
          const distance = (coordinates[0] - point[0]) ** 2 + (coordinates[1] - point[1]) ** 2;
          return !best || distance < best.distance ? { id: String(item.properties?.id || item.id || ""), point: [coordinates[0], coordinates[1]], distance } : best;
        }, null);
        if (currentTool === "line") {
          if (!nearest) return;
          const currentLineStart = lineStartRef.current;
          if (!currentLineStart) { updateLineStart({ point: nearest.point, bus: nearest.id }); return; }
          const id = `LINE-MANUAL-${Date.now()}`;
          commit((copy) => copy.features.push({ type:"Feature", id, geometry:{ type:"LineString", coordinates:[currentLineStart.point,nearest.point] }, properties:{ ...common, id, name:id, element_type:"line", from_bus:currentLineStart.bus, to_bus:nearest.id, upstream_bus:currentLineStart.bus, downstream_bus:nearest.id, network_role:"feeder_branch" } }));
          updateLineStart(null);
          return;
        }
        const id = `${currentTool.toUpperCase()}-MANUAL-${Date.now()}`;
        const elementType = currentTool === "bus" ? "bus" : currentTool === "transformer" ? "distribution_transformer" : "load";
        const bus = currentTool === "bus" ? id : nearest?.id;
        commit((copy) => copy.features.push({ type:"Feature", id, geometry:{ type:"Point", coordinates:currentTool === "bus" || !nearest ? point : nearest.point }, properties:{ ...common, id, name:id, element_type:elementType, bus, inferred:false } }));
      });
      const bounds = layer.getBounds();
      if (bounds.isValid()) map.fitBounds(bounds.pad(0.12), { animate: false });
      destroy = () => {
        // Cancela zoom/pan animado antes de desmontar. Leaflet puede dejar un
        // frame pendiente que intenta leer `_leaflet_pos` de un panel ya
        // eliminado cuando React cambia de alimentador o de vista.
        const wheel = map.scrollWheelZoom as typeof map.scrollWheelZoom & { _timer?: ReturnType<typeof setTimeout>; _delta?: number; _startTime?: number | null };
        if (wheel._timer !== undefined) {
          clearTimeout(wheel._timer);
          wheel._timer = undefined;
        }
        wheel._delta = 0;
        wheel._startTime = null;
        wheel.disable();
        map.doubleClickZoom.disable();
        map.touchZoom.disable();
        map.boxZoom.disable();
        map.keyboard.disable();
        map.dragging.disable();
        map.stop();
        map.closePopup();
        map.off();
        layer.off();
        editHandles.clearLayers();
        // Leaflet Canvas no siempre cancela `_redrawRequest` al desmontarse.
        // Si el frame se ejecuta después de borrar `_ctx`, `_clear()` intenta
        // llamar clearRect sobre undefined.
        const pendingCanvas = canvasRenderer as typeof canvasRenderer & { _redrawRequest?: number };
        if (pendingCanvas._redrawRequest !== undefined) {
          L.Util.cancelAnimFrame(pendingCanvas._redrawRequest);
          pendingCanvas._redrawRequest = undefined;
        }
        layer.remove();
        canvasRenderer.remove();
        map.remove();
      };
    });
    return () => { disposed = true; destroy(); };
  }, [visibleData, editable, feeders]);
  if (!data) return <section className="map-empty"><strong>Vista geográfica</strong><span>Cargue un GeoJSON para visualizar el modelo eléctrico.</span></section>;
  return <section ref={panel} className={`map-panel ${editable ? "editable-map" : ""}`}><div className="map-actions"><div><strong>{editable ? "Editor geográfico del modelo eléctrico" : "Plano eléctrico georreferenciado a escala"}</strong><span>{editable ? "Cada color identifica un alimentador desde su subestación hasta el final de sus ramales." : `🟢 Conforme · 🟠 Preventivo · 🔴 Incumplimiento · ⚪ Sin resultado · perfil ${metadata?.normative?.profile || "configurado"}`}</span><span>{feeders.length - hiddenFeeders.size} de {feeders.length} alimentadores seleccionados/visibles · cambios guardados automáticamente</span>{exportStatus && <span role="status">{exportStatus}</span>}</div><div className="map-downloads"><button type="button" onClick={() => panel.current?.requestFullscreen()}>Pantalla completa</button><button type="button" onClick={() => downloadGeoJson(data)}>Descargar GeoJSON</button><button type="button" onClick={() => downloadKml(data)}>Exportar KML</button><button type="button" disabled={!activeFeeder} onClick={exportActiveFeeder}>DGS: alimentador activo</button><button type="button" disabled={feeders.length-hiddenFeeders.size<1} onClick={exportVisibleFeeders}>DGS: seleccionados ({feeders.length-hiddenFeeders.size})</button><button type="button" onClick={exportCompleteMap}>DGS: toda la red cargada</button></div></div>{editable && <><div className="map-editor-tools" role="toolbar"><select aria-label="Alimentador activo para edición y exportación individual DGS" value={activeFeeder} onChange={(event) => { setActiveFeeder(event.target.value); setExportStatus(""); }}>{feeders.map((item) => <option key={item.id} value={item.id}>{feederCode(item.id)} · {item.id}</option>)}</select>{([['select','Seleccionar/mover'],['bus','Nueva barra'],['line',lineStart ? 'Finalizar tramo' : 'Nuevo tramo'],['transformer','Nuevo transformador'],['load','Nueva carga'],['delete','Eliminar']] as Array<[EditTool,string]>).map(([value,label]) => <button className={tool === value ? "active" : ""} key={value} type="button" onClick={() => { setTool(value); if(value !== 'line') setLineStart(null); }}>{label}</button>)}</div>{selectedId && <div className="map-property-editor"><header><strong>Propiedades eléctricas</strong><span>{selectedId} · {selectedType}</span></header><label>Nombre<input value={String(draft.name || "")} onChange={(event) => setDraft((current) => ({...current,name:event.target.value}))} /></label><label>Alimentador<select value={String(draft.feeder_id || activeFeeder)} onChange={(event) => { const feeder=feeders.find((item) => item.id === event.target.value); setDraft((current) => ({...current,feeder_id:event.target.value,feeder_color:feeder?.color || current.feeder_color})); }}>{feeders.map((item) => <option key={item.id} value={item.id}>{feederCode(item.id)} · {item.id}</option>)}</select></label>{(ELECTRICAL_FIELDS[selectedType] || []).map(([key,label,unit]) => <label key={key}>{label}<span><input type="number" step="any" value={String(draft[key] || "")} onChange={(event) => setDraft((current) => ({...current,[key]:event.target.value}))} /> {unit}</span></label>)}<label className="property-check"><input type="checkbox" checked={draft.in_service !== false && draft.in_service !== "false"} onChange={(event) => setDraft((current) => ({...current,in_service:event.target.checked}))} /> En servicio</label><button type="button" onClick={applyProperties}>Aplicar cambios</button><button type="button" onClick={() => {setSelectedId("");setDraft({});}}>Cerrar</button></div>}</>}{feeders.length > 0 && <details className="feeder-filter"><summary>Seleccionar alimentadores para mapa y DGS ({feeders.length - hiddenFeeders.size} seleccionados)</summary><div className="feeder-filter-actions"><button type="button" onClick={() => {setHiddenFeeders(new Set());setShowUnassigned(false);setShowTies(false);}}>Seleccionar todos</button><button type="button" onClick={() => {setHiddenFeeders(new Set(feeders.map((item) => item.id)));setShowUnassigned(false);setShowTies(false);}}>Deseleccionar todos</button><button type="button" onClick={() => { const group=feederGroup(activeFeeder); setHiddenFeeders(new Set(feeders.filter((item) => feederGroup(item.id)!==group).map((item) => item.id))); }}>Seleccionar subestación {feederGroup(activeFeeder)}</button><label className="unassigned-toggle"><input type="checkbox" checked={showTies} onChange={(event) => setShowTies(event.target.checked)} /> Amarres abiertos ({tieCount})</label><label className="unassigned-toggle"><input type="checkbox" checked={showUnassigned} onChange={(event) => setShowUnassigned(event.target.checked)} /> Sin alimentador ({unassignedCount})</label></div><div className="feeder-list">{feeders.map((feeder) => <label key={feeder.id}><input type="checkbox" checked={!hiddenFeeders.has(feeder.id)} onChange={() => setHiddenFeeders((current) => { const next = new Set(current); if (next.has(feeder.id)) next.delete(feeder.id); else next.add(feeder.id); return next; })} /><i style={{ backgroundColor: feeder.color }} /> <span><b>{feederCode(feeder.id)}</b> · {feeder.id}</span></label>)}</div></details>}<div ref={container} className="map-canvas" /></section>;
}
