"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import type { GeoJsonObject } from "geojson";
import { MapViewer } from "./MapViewer";
import { ElectricalSingleLine } from "./ElectricalSingleLine";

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
  missingFiles?: string[];
  validationLayers?: Array<{ name: string; status: string; message: string }>;
  modelReady?: boolean;
  updatedAt?: string;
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
  thermal_ratings_verified?: boolean;
  thermal_note?: string | null;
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
  ["recloser_siting", "Ubicación de reconectadores (preselección)", true],
  ["voltage_regulator_siting", "Ubicación de reguladores de tensión (preselección)", true],
  ["load_transfer", "Transferencia de carga entre alimentadores", true],
  ["short_circuit", "Cortocircuito (pendiente)", false],
  ["voltage_stability", "Estabilidad de tensión (pendiente)", false],
  ["reliability", "Confiabilidad (pendiente)", false],
  ["protection", "Protecciones (pendiente)", false],
  ["pide", "Planeamiento 20 años y PIDE (lote JSON independiente)", true],
] as const;

function ResultCard({ result }: { result: UploadResult }) {
  const finished = result.status === "completed" || result.status === "completed_with_warnings";
  const failed = !result.ok || result.status === "failed";
  const uploaded = result.ok && result.status === "received";
  const incomplete = result.ok && result.status === "incomplete";
  const progress = Math.min(100, Math.max(0, Number(result.progress) || 0));
  return (
    <section className={`result ${failed ? "failure" : incomplete ? "incomplete" : finished ? "success" : "processing"}`} aria-live="polite">
      <span className="result-mark">{failed || incomplete ? "!" : finished ? "✓" : "…"}</span>
      <div>
        <strong>{failed ? "La operación falló" : incomplete ? "Carga incompleta" : uploaded ? "Archivos cargados" : finished ? "Estudios terminados" : "Estudios en ejecución"}</strong>
        {result.ok ? (
          <>
            <p>{result.message}</p>
            <p>Estado: <b>{result.status}</b> · lote {result.batchId}</p>
            <div className="progress-status">
              <span>Progreso de ejecución</span>
              <b>{progress.toFixed(0)} %</b>
            </div>
            <progress aria-label={`Progreso de ejecución: ${progress.toFixed(0)} %`} max="100" value={progress}>{progress}%</progress>
            {result.missingFiles?.length ? <p><b>Faltantes:</b> {result.missingFiles.join(" · ")}</p> : null}
            {result.validationLayers?.length ? <ul className="layer-status">{result.validationLayers.map((layer) => <li key={layer.name} className={layer.status}><b>{layer.status === "complete" ? "✓" : layer.status === "blocked" || layer.status === "missing" ? "!" : "…"}</b><span>{layer.name}</span><small>{layer.message}</small></li>)}</ul> : null}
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
  const [mapSaveState, setMapSaveState] = useState("Guardado local");
  const fileInput = useRef<HTMLInputElement>(null);
  const persistedFiles = result?.ok && result.batchId && result.files?.length ? result.files : [];

  useEffect(() => {
    const batchId = window.localStorage.getItem("flujos:lastBatchId");
    if (!batchId) return;
    void fetch(`http://127.0.0.1:8765/jobs/${batchId}`, { cache: "no-store" })
      .then((response) => response.ok ? response.json() as Promise<UploadResult> : null)
      .then((payload) => { if (payload) setResult(payload); })
      .catch(() => window.localStorage.removeItem("flujos:lastBatchId"));
  }, []);

  useEffect(() => {
    if (result?.batchId) window.localStorage.setItem("flujos:lastBatchId", result.batchId);
  }, [result?.batchId]);

  useEffect(() => {
    // Un fallo puede recuperarse al reiniciar/reprocesar el trabajador. Se
    // continúa sondeando ese estado para no dejar la pantalla congelada con
    // un error antiguo; solo los cierres satisfactorios son terminales aquí.
    if (!result?.batchId || ["completed", "completed_with_warnings"].includes(result.status || "")) return;
    const timer = window.setInterval(async () => {
      try {
        const response = await fetch(`http://127.0.0.1:8765/jobs/${result.batchId}`, { cache: "no-store" });
        if (response.ok) {
          const update = await response.json() as UploadResult;
          setResult((current) => ({ ...current, ...update, batchId: update.batchId || current?.batchId }));
        }
      } catch { /* el siguiente sondeo reintenta mientras el trabajador arranca */ }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [result?.batchId, result?.status]);

  useEffect(() => {
    if (!result?.batchId || !["received", "queued", "validating", "running", "completed", "completed_with_warnings"].includes(result.status || "")) return;
    void fetch(`http://127.0.0.1:8765/jobs/${result.batchId}/network.geojson?revision=${encodeURIComponent(result.updatedAt || "latest")}`, { cache: "no-store" })
      .then((response) => response.ok ? response.json() as Promise<GeoJsonObject> : null)
      .then((payload) => { if (payload) setMapData(payload); })
      .catch(() => undefined);
  }, [result?.batchId, result?.status, result?.updatedAt]);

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
    setStudies((current) => {
      if (current.includes(study)) return current.filter((item) => item !== study);
      // PIDE usa un contrato JSON documental propio y el trabajador lo
      // ejecuta como lote independiente. Evita una combinación que la API
      // necesariamente rechazaría.
      if (study === "pide") return ["pide"];
      return [...current.filter((item) => item !== "pide"), study];
    });
  }

  function validateStudySelection() {
    if (!studies.length) throw new Error("Seleccione al menos un estudio.");
    if (studies.includes("pide") && studies.length !== 1) throw new Error("PIDE debe ejecutarse como lote JSON independiente.");
  }

  function saveMap(updated: GeoJsonObject) {
    setMapData(updated);
    if (!result?.batchId) return;
    setMapSaveState("Sincronizando…");
    void fetch(`http://127.0.0.1:8765/jobs/${result.batchId}/network.geojson`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(updated) })
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const payload = await response.json() as { storage?: { mongodb?: string } };
        setMapSaveState(payload.storage?.mongodb === "saved" ? "Guardado en MongoDB" : "Guardado local · MongoDB no disponible");
      })
      .catch(() => setMapSaveState("Pendiente de sincronización · respaldo local activo"));
  }

  async function selectFiles(selected: FileList | null) {
    const next = Array.from(selected || []);
    setResult(null);
    setFiles(next);
    const pideInput = next.length === 1 && next[0].name.toLowerCase().endsWith(".json");
    setStudies((current) => {
      if (pideInput || !current.includes("pide")) return current;
      return ["power_flow", "pinn_screening"];
    });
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
      validateStudySelection();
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

  async function executeStudies() {
    if (!result?.batchId || !["received", "completed", "completed_with_warnings", "failed"].includes(result.status || "")) return;
    setBusy(true);
    try {
      validateStudySelection();
      const data = new FormData();
      data.append("studies", JSON.stringify(studies));
      const response = await fetch(`http://127.0.0.1:8765/jobs/${result.batchId}/execute`, { method: "POST", body: data });
      const payload = await response.json() as UploadResult & { detail?: string };
      setResult(response.ok ? payload : { ok: false, batchId: result.batchId, error: payload.detail || payload.error || "Ejecución rechazada" });
    } catch (error) {
      setResult({ ok: false, batchId: result.batchId, error: error instanceof Error ? error.message : "Error inesperado" });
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
          <button className={mode === "local" ? "active" : ""} onClick={() => { setMode("local"); setResult(null); }} type="button">Archivos locales</button>
          <button className={mode === "remote" ? "active" : ""} onClick={() => { setMode("remote"); setResult(null); }} type="button">Nube o URL</button>
        </div>
        <form onSubmit={submit}>
          <div className="study-row">
            <details className="study-picker">
              <summary>{studies.length ? `${studies.length} estudio(s) seleccionado(s)` : "Seleccionar estudios"}</summary>
              <div><button className="study-select-compatible" type="button" onClick={() => setStudies(["power_flow", "pinn_screening"])}>Seleccionar estudios compatibles</button>{STUDIES.map(([value, label, available]) => <label key={value}><input type="checkbox" disabled={!available} checked={studies.includes(value)} onChange={() => toggleStudy(value)} /> {label}</label>)}</div>
            </details>
            {studies.includes("pide") && <small className="study-note">PIDE requiere únicamente su archivo JSON de entrada; se ejecuta separado de los estudios eléctricos.</small>}
            <input aria-label="Identificador del sistema" placeholder="Sistema (opcional)" value={systemId} onChange={(event) => { setSystemId(event.target.value); setResult(null); }} />
            <input aria-label="Revisión" placeholder="Revisión (opcional)" value={revision} onChange={(event) => { setRevision(event.target.value); setResult(null); }} />
          </div>
          {mode === "local" ? (
            <label className={`dropzone ${!files.length && persistedFiles.length ? "loaded" : ""}`}>
              <input ref={fileInput} multiple type="file" accept=".dgs,.csv,.xlsx,.xls,.json,.xml,.geojson,.gpkg,.zip,.mdb,.accdb,.txt" onChange={(event) => void selectFiles(event.target.files)} />
              <span className="upload-icon">{!files.length && persistedFiles.length ? "✓" : "↑"}</span>
              <strong>{files.length ? `${files.length} archivo(s) seleccionado(s)` : persistedFiles.length ? `${persistedFiles.length} archivo(s) cargado(s) en el lote` : "Selecciona todos los archivos del sistema"}</strong>
              <small>DGS · CYME · GIS/IGEA · Excel · CSV · JSON/XML · carga local transmitida por streaming</small>
              {files.length > 0 && <span className="file-names">{files.map((file) => file.name).join(" · ")}</span>}
              {!files.length && persistedFiles.length > 0 && <><span className="file-names">{persistedFiles.map((file) => file.name).join(" · ")}</span><span className="loaded-note">Lote almacenado en el servidor · listo para ejecutar</span></>}
            </label>
          ) : (
            <div className="remote-box"><label htmlFor="remote-url">Enlace HTTPS del archivo o paquete ZIP</label><input id="remote-url" type="url" placeholder="https://storage.example/modelo.zip" value={url} onChange={(event) => { setUrl(event.target.value); setResult(null); }} /><small>Drive, Dropbox, OneDrive, Azure, S3 o R2.</small></div>
          )}
          <div className="action-row">
            <button className="secondary" type="button" disabled={busy || mode !== "local"} onClick={() => fileInput.current?.click()}>Actualizar selección</button>
            <button className="primary" type="submit" disabled={busy || !studies.length || (mode === "local" ? !files.length : !url)}>{busy ? "Procesando…" : "Cargar archivos"}</button>
            <button className="execute" type="button" disabled={busy || !studies.length || !result?.batchId || !["received", "completed", "completed_with_warnings", "failed"].includes(result.status || "")} onClick={() => void executeStudies()}>Ejecutar estudios</button>
          </div>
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
          {solver.thermal_ratings_verified === false ? <p className="validation-note"><b>Evaluación térmica pendiente.</b> {solver.thermal_note}</p> : solver.highest_loaded_lines.length > 0 && <div className="result-table"><strong>Líneas más cargadas</strong><table><thead><tr><th>Línea</th><th>Carga</th></tr></thead><tbody>{solver.highest_loaded_lines.slice(0, 5).map((line) => <tr key={line.line_id}><td>{line.line_id}</td><td>{line.loading_percent.toFixed(2)} %</td></tr>)}</tbody></table></div>}
        </article>)}</div>
        <p className="validation-note"><b>{technical.validation.issue_count}</b> diferencias fuera de tolerancia. {technical.validation.note}</p>
      </section>}
      {resultsError && <p className="results-error">{resultsError}</p>}
      <section className="view-switch" aria-label="Vista del modelo">
        <button type="button" className={modelView === "sld" ? "active" : ""} onClick={() => setModelView("sld")}>Diagrama unifilar</button>
        <button type="button" className={modelView === "map" ? "active" : ""} onClick={() => setModelView("map")}>Mapa geográfico</button>
      </section>
      {modelView === "map" ? <MapViewer data={mapData} editable onChange={saveMap} syncStatus={mapSaveState} /> : <ElectricalSingleLine data={mapData} />}
    </main>
  );
}
