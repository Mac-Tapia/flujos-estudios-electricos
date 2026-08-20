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

const STUDIES = [
  ["power_flow", "Flujo de potencia", true],
  ["pinn_screening", "Evaluación PINN/GNN (preparación de datos)", true],
  ["short_circuit", "Cortocircuito (pendiente)", false],
  ["voltage_stability", "Estabilidad de tensión (pendiente)", false],
  ["reliability", "Confiabilidad (pendiente)", false],
  ["protection", "Protecciones (pendiente)", false],
  ["network_planning", "Planificación de red (pendiente)", false],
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
      <section className="view-switch" aria-label="Vista del modelo">
        <button type="button" className={modelView === "sld" ? "active" : ""} onClick={() => setModelView("sld")}>Diagrama unifilar</button>
        <button type="button" className={modelView === "map" ? "active" : ""} onClick={() => setModelView("map")}>Mapa geográfico</button>
      </section>
      {modelView === "map" || !mapData ? <MapViewer data={mapData} /> : <SingleLineDiagram data={mapData} />}
    </main>
  );
}
