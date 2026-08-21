"use client";

import { FormEvent, useEffect, useState } from "react";
import type { GeoJsonObject } from "geojson";
import { MapViewer } from "./MapViewer";
import { SingleLineDiagram } from "./SingleLineDiagram";

type UploadResult = {
  ok: boolean;
  batchId?: string;
  status?: string;
  files?: Array<{ name: string; size: number; datasetType: string; sha256: string }>;
  studies?: string[];
  progress?: number;
  message?: string;
  artifacts?: Array<{ name: string; url: string }>;
  error?: string;
};

type SolverSummary = {
  converged: boolean;
  bus_count: number;
  line_count: number;
  min_voltage_pu: number | null;
  max_voltage_pu: number | null;
  max_loading_percent: number | null;
  lowest_voltage_buses: Array<{ bus_id: string; voltage_pu: number; angle_deg: number }>;
  highest_loaded_lines: Array<{ line_id: string; loading_percent: number }>;
};

type TechnicalSummary = {
  network: { name: string; revision?: string; counts: Record<string, number> };
  solvers: Record<string, SolverSummary>;
  validation: { ok: boolean; status: string; issue_count: number; approval_allowed: boolean; note?: string };
  production_ready: boolean;
};

const STUDIES = [
  ["power_flow", "Flujo de potencia", true],
  ["pinn_screening", "Evaluación PINN/GNN (preparación de datos)", true],
  ["short_circuit", "Cortocircuito (pendiente)", false],
  ["voltage_stability", "Estabilidad de tensión (pendiente)", false],
  ["reliability", "Confiabilidad (pendiente)", false],
  ["protection", "Protecciones (pendiente)", false],
  ["pide", "Planeamiento 20 años y PIDE", true],
] as const;

function ResultCard({ result }: { result: UploadResult }) {
  const finished = result.status === "completed" || result.status === "completed_with_warnings";
  const failed = !result.ok || result.status === "failed";
  return (
    <section className={`result ${failed ? "failure" : finished ? "success" : "processing"}`} aria-live="polite">
      <span className="result-mark">{failed ? "!" : finished ? "✓" : "…"}</span>
      <div>
        <strong>{failed ? "El estudio falló" : finished ? "Estudios terminados" : "Estudios en ejecución"}</strong>
        {result.ok ? (
          <>
            <p>{result.message}</p>
            <p>Estado: <b>{result.status}</b> · lote {result.batchId}</p>
            <progress max="100" value={result.progress || 0}>{result.progress || 0}%</progress>
            {result.artifacts?.map((item) => <a className="artifact" key={item.url} href={`http://127.0.0.1:8765${item.url}`}>{item.name}</a>)}
          </>
        ) : <p>{result.error}</p>}
      </div>
    </section>
  );
}

export default function Home() {
  const [mode, setMode] = useState<"local" | "remote">("local");
  const [files, setFiles] = useState<File[]>([]);
  const [url, setUrl] = useState("");
  const [systemId, setSystemId] = useState("");
  const [revision, setRevision] = useState("");
  const [studies, setStudies] = useState<string[]>(["power_flow"]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [mapData, setMapData] = useState<GeoJsonObject | null>(null);
  const [modelView, setModelView] = useState<"map" | "sld">("sld");
  const [technical, setTechnical] = useState<TechnicalSummary | null>(null);
  const [resultsError, setResultsError] = useState("");

  useEffect(() => {
    const batchId = window.localStorage.getItem("flujos:lastBatchId");
    if (!batchId) return;
    void fetch(`http://127.0.0.1:8765/jobs/${batchId}`)
      .then((response) => response.ok ? response.json() as Promise<UploadResult> : null)
      .then((payload) => { if (payload) setResult(payload); })
      .catch(() => window.localStorage.removeItem("flujos:lastBatchId"));
  }, []);

  useEffect(() => {
    if (result?.batchId) window.localStorage.setItem("flujos:lastBatchId", result.batchId);
  }, [result?.batchId]);

  useEffect(() => {
    if (!result?.batchId || ["completed", "completed_with_warnings", "failed"].includes(result.status || "")) return;
    const timer = window.setInterval(async () => {
      try {
        const response = await fetch(`http://127.0.0.1:8765/jobs/${result.batchId}`);
        if (response.ok) {
          const update = await response.json() as UploadResult;
          setResult((current) => ({ ...current, ...update, batchId: update.batchId || current?.batchId }));
        }
      } catch { /* el siguiente sondeo reintenta mientras el trabajador arranca */ }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [result?.batchId, result?.status]);

  useEffect(() => {
    if (mapData || !result?.batchId || !["completed", "completed_with_warnings"].includes(result.status || "")) return;
    void fetch(`http://127.0.0.1:8765/jobs/${result.batchId}/network.geojson`)
      .then((response) => response.ok ? response.json() as Promise<GeoJsonObject> : null)
      .then((payload) => { if (payload) setMapData(payload); })
      .catch(() => undefined);
  }, [mapData, result?.batchId, result?.status]);

  useEffect(() => {
    if (!result?.batchId || !["completed", "completed_with_warnings"].includes(result.status || "")) return;
    void fetch(`http://127.0.0.1:8765/jobs/${result.batchId}/results-summary`)
      .then((response) => {
        if (!response.ok) throw new Error("No se pudo cargar el resumen técnico");
        return response.json() as Promise<TechnicalSummary>;
      })
      .then((payload) => { setTechnical(payload); setResultsError(""); })
      .catch((error: unknown) => setResultsError(error instanceof Error ? error.message : "Error al cargar resultados"));
  }, [result?.batchId, result?.status]);

  function toggleStudy(study: string) {
    setStudies((current) => current.includes(study) ? current.filter((item) => item !== study) : [...current, study]);
  }

  async function selectFiles(selected: FileList | null) {
    const next = Array.from(selected || []);
    setFiles(next);
    const geojson = next.find((file) => file.name.toLowerCase().endsWith(".geojson"));
    if (!geojson) { setMapData(null); return; }
    try {
      const parsed = JSON.parse(await geojson.text()) as GeoJsonObject;
      if (!["FeatureCollection", "Feature", "Point", "LineString", "Polygon", "MultiPoint", "MultiLineString", "MultiPolygon"].includes(parsed.type)) throw new Error("Tipo GeoJSON no admitido");
      setMapData(parsed);
    } catch {
      setMapData(null);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setResult(null);
    try {
      if (!studies.length) throw new Error("Seleccione al menos un estudio.");
      const data = new FormData();
      if (mode === "local") {
        if (!files.length) throw new Error("Seleccione uno o más archivos.");
        files.forEach((file) => data.append("files", file));
      } else {
        if (!url) throw new Error("Indique un enlace HTTPS.");
        data.append("url", url);
      }
      data.append("studies", JSON.stringify(studies));
      data.append("systemId", systemId);
      data.append("revision", revision);
      const response = await fetch("http://127.0.0.1:8765/jobs", { method: "POST", body: data });
      const payload = await response.json() as UploadResult & { detail?: string };
      setResult(response.ok ? payload : { ok: false, error: payload.detail || payload.error || "Carga rechazada" });
    } catch (error) {
      setResult({ ok: false, error: error instanceof Error ? error.message : "Error inesperado" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <header className="topbar"><div className="brand"><span>F</span> FLUJOS</div><div className="status"><i /> Orquestación abierta</div></header>
      <section className="hero">
        <p className="eyebrow">PORTAL DE ESTUDIOS ELÉCTRICOS</p>
        <h1>Carga el sistema y elige <em>qué estudiar.</em></h1>
        <p className="lede">El lote se clasifica, consolida y envía al flujo abierto pandapower, GridLAB-D y PINN/GNN según los estudios seleccionados.</p>
      </section>

      <section className="workspace">
        <div className="tabs" role="tablist" aria-label="Origen del archivo">
          <button className={mode === "local" ? "active" : ""} onClick={() => setMode("local")} type="button">Archivos locales</button>
          <button className={mode === "remote" ? "active" : ""} onClick={() => setMode("remote")} type="button">Nube o URL</button>
        </div>
        <form onSubmit={submit}>
          <div className="study-row">
            <details className="study-picker">
              <summary>{studies.length ? `${studies.length} estudio(s) seleccionado(s)` : "Seleccionar estudios"}</summary>
              <div>{STUDIES.map(([value, label, available]) => <label key={value}><input type="checkbox" disabled={!available} checked={studies.includes(value)} onChange={() => toggleStudy(value)} /> {label}</label>)}</div>
            </details>
            <input aria-label="Identificador del sistema" placeholder="Sistema (opcional)" value={systemId} onChange={(event) => setSystemId(event.target.value)} />
            <input aria-label="Revisión" placeholder="Revisión (opcional)" value={revision} onChange={(event) => setRevision(event.target.value)} />
          </div>
          {mode === "local" ? (
            <label className="dropzone">
              <input multiple type="file" accept=".dgs,.csv,.xlsx,.xls,.json,.xml,.geojson,.gpkg,.zip,.mdb,.accdb,.txt" onChange={(event) => void selectFiles(event.target.files)} />
              <span className="upload-icon">↑</span>
              <strong>{files.length ? `${files.length} archivo(s) seleccionado(s)` : "Selecciona todos los archivos del sistema"}</strong>
              <small>DGS · CYME · GIS/IGEA · Excel · CSV · JSON/XML · carga local transmitida por streaming</small>
              {files.length > 0 && <span className="file-names">{files.map((file) => file.name).join(" · ")}</span>}
            </label>
          ) : (
            <div className="remote-box"><label htmlFor="remote-url">Enlace HTTPS del archivo o paquete ZIP</label><input id="remote-url" type="url" placeholder="https://storage.example/modelo.zip" value={url} onChange={(event) => setUrl(event.target.value)} /><small>Drive, Dropbox, OneDrive, Azure, S3 o R2.</small></div>
          )}
          <button className="primary" disabled={busy || !studies.length || (mode === "local" ? !files.length : !url)}>{busy ? "Creando lote…" : "Cargar y ejecutar estudios"}</button>
        </form>
        {result && <ResultCard result={result} />}
      </section>
      <section className="pipeline" aria-label="Flujo de procesamiento"><div><b>01</b><strong>Lote</strong><span>Archivos + estudios</span></div><div><b>02</b><strong>Modelo único</strong><span>Identidad y topología</span></div><div><b>03</b><strong>Solvers</strong><span>pandapower · GridLAB-D</span></div><div><b>04</b><strong>Resultado</strong><span>Validación · PINN/GNN</span></div></section>
      {technical && <section className="technical-results">
        <div className="results-heading"><div><p className="eyebrow">RESULTADOS TÉCNICOS</p><h2>{technical.network.name}</h2></div><span className={technical.validation.ok ? "validated" : "warning"}>{technical.validation.ok ? "Validación conforme" : "Con diferencias de validación"}</span></div>
        <div className="network-counts">{Object.entries(technical.network.counts || {}).map(([name, value]) => <article key={name}><b>{value}</b><span>{name.replaceAll("_", " ")}</span></article>)}</div>
        <div className="solver-grid">{Object.entries(technical.solvers).map(([name, solver]) => <article key={name}>
          <header><h3>{name}</h3><span>{solver.converged ? "Convergente" : "No convergente"}</span></header>
          <dl><div><dt>Tensión mínima</dt><dd>{solver.min_voltage_pu?.toFixed(4) ?? "—"} pu</dd></div><div><dt>Tensión máxima</dt><dd>{solver.max_voltage_pu?.toFixed(4) ?? "—"} pu</dd></div><div><dt>Cargabilidad máxima</dt><dd>{solver.max_loading_percent?.toFixed(2) ?? "—"} %</dd></div></dl>
          {solver.lowest_voltage_buses.length > 0 && <div className="result-table"><strong>Barras con menor tensión</strong><table><thead><tr><th>Barra</th><th>V (pu)</th><th>Ángulo</th></tr></thead><tbody>{solver.lowest_voltage_buses.slice(0, 5).map((bus) => <tr key={bus.bus_id}><td>{bus.bus_id}</td><td>{bus.voltage_pu.toFixed(4)}</td><td>{bus.angle_deg.toFixed(2)}°</td></tr>)}</tbody></table></div>}
          {solver.highest_loaded_lines.length > 0 && <div className="result-table"><strong>Líneas más cargadas</strong><table><thead><tr><th>Línea</th><th>Carga</th></tr></thead><tbody>{solver.highest_loaded_lines.slice(0, 5).map((line) => <tr key={line.line_id}><td>{line.line_id}</td><td>{line.loading_percent.toFixed(2)} %</td></tr>)}</tbody></table></div>}
        </article>)}</div>
        <p className="validation-note"><b>{technical.validation.issue_count}</b> diferencias fuera de tolerancia. {technical.validation.note}</p>
      </section>}
      {resultsError && <p className="results-error">{resultsError}</p>}
      <section className="view-switch" aria-label="Vista del modelo">
        <button type="button" className={modelView === "sld" ? "active" : ""} onClick={() => setModelView("sld")}>Diagrama unifilar</button>
        <button type="button" className={modelView === "map" ? "active" : ""} onClick={() => setModelView("map")}>Mapa geográfico</button>
      </section>
      {modelView === "map" ? <MapViewer data={mapData} /> : mapData ? <SingleLineDiagram data={mapData} /> : <section className="map-empty"><strong>Diagrama no disponible</strong><span>El DGS no contiene geometría GeoJSON. Los resultados eléctricos se muestran en las tablas superiores.</span></section>}
    </main>
  );
}
