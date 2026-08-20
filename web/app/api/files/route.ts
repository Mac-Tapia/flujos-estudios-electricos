import { env } from "cloudflare:workers";

const MAX_BYTES = 100 * 1024 * 1024;
const MAX_FILES = 20;
const EXTENSIONS = new Set(["dgs", "csv", "xlsx", "xls", "json", "xml", "geojson", "gpkg", "zip", "mdb", "accdb", "txt"]);
const STUDIES = new Set(["power_flow", "short_circuit", "voltage_stability", "reliability", "protection", "network_planning", "pinn_screening"]);
const DATASET_TYPES: Record<string, string> = {
  dgs: "PowerFactory DGS", csv: "Tabla CSV", xlsx: "Libro Excel", xls: "Libro Excel legado",
  json: "JSON", xml: "XML de intercambio", geojson: "GIS GeoJSON", gpkg: "GIS GeoPackage",
  zip: "Paquete GIS/CYME", mdb: "CYME/Access MDB", accdb: "CYME/Access ACCDB", txt: "Tabla delimitada",
};

function safeName(value: string) {
  const name = value.split(/[\\/]/).pop()?.replace(/[^a-zA-Z0-9._-]/g, "_") || "archivo";
  if (!EXTENSIONS.has(name.split(".").pop()?.toLowerCase() || "")) throw new Error(`Formato no permitido: ${name}`);
  return name;
}

function datasetType(name: string) {
  return DATASET_TYPES[name.split(".").pop()?.toLowerCase() || ""] || "Desconocido";
}

function validateRemoteUrl(raw: string) {
  const url = new URL(raw);
  if (url.protocol !== "https:") throw new Error("Solo se permiten enlaces HTTPS");
  const host = url.hostname.toLowerCase();
  const allowed = ["drive.google.com", "docs.google.com", "dropbox.com", "dropboxusercontent.com", "onedrive.live.com", "1drv.ms", "blob.core.windows.net", "amazonaws.com", "r2.cloudflarestorage.com"];
  if (!allowed.some((domain) => host === domain || host.endsWith(`.${domain}`))) throw new Error("Proveedor de nube no permitido");
  return url;
}

async function fetchRemote(initial: URL) {
  let url = initial;
  for (let redirects = 0; redirects <= 3; redirects += 1) {
    const response = await fetch(url, { redirect: "manual" });
    if (![301, 302, 303, 307, 308].includes(response.status)) return response;
    const location = response.headers.get("location");
    if (!location) throw new Error("Redirección remota inválida");
    url = validateRemoteUrl(new URL(location, url).toString());
  }
  throw new Error("Demasiadas redirecciones remotas");
}

async function readLimited(response: Response) {
  if (!response.body) throw new Error("El origen remoto no devolvió contenido");
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > MAX_BYTES) { await reader.cancel(); throw new Error("El archivo supera 100 MB"); }
    chunks.push(value);
  }
  const combined = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) { combined.set(chunk, offset); offset += chunk.byteLength; }
  return combined.buffer;
}

async function digest(buffer: ArrayBuffer) {
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", buffer));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function parseStudies(raw: FormDataEntryValue | null) {
  let requested: unknown;
  try { requested = JSON.parse(String(raw || "[]")); } catch { throw new Error("Selección de estudios inválida"); }
  if (!Array.isArray(requested) || !requested.length || requested.some((item) => typeof item !== "string" || !STUDIES.has(item))) throw new Error("Seleccione al menos un estudio válido");
  return [...new Set(requested as string[])];
}

export async function POST(request: Request) {
  try {
    const data = await request.formData();
    const studies = parseStudies(data.get("studies"));
    const systemId = String(data.get("systemId") || "").trim().slice(0, 120);
    const revision = String(data.get("revision") || "").trim().slice(0, 120);
    const batchId = `${Date.now()}-${crypto.randomUUID()}`;
    const uploads: Array<{ name: string; contentType: string; buffer: ArrayBuffer; source: string }> = [];
    const localFiles = data.getAll("files").filter((item): item is File => item instanceof File);
    if (localFiles.length > MAX_FILES) throw new Error(`Máximo ${MAX_FILES} archivos por lote`);
    for (const file of localFiles) uploads.push({ name: safeName(file.name), contentType: file.type || "application/octet-stream", buffer: await file.arrayBuffer(), source: "local_upload" });
    const remoteRaw = String(data.get("url") || "").trim();
    if (remoteRaw) {
      const url = validateRemoteUrl(remoteRaw);
      const remote = await fetchRemote(url);
      if (!remote.ok) throw new Error(`El origen remoto respondió ${remote.status}`);
      if (Number(remote.headers.get("content-length") || 0) > MAX_BYTES) throw new Error("El archivo supera 100 MB");
      uploads.push({ name: safeName(decodeURIComponent(url.pathname)), contentType: remote.headers.get("content-type") || "application/octet-stream", buffer: await readLimited(remote), source: "remote_https" });
    }
    if (!uploads.length) throw new Error("No se recibió ningún archivo");

    const files = [];
    for (const upload of uploads) {
      if (!upload.buffer.byteLength || upload.buffer.byteLength > MAX_BYTES) throw new Error(`${upload.name}: tamaño inválido o superior a 100 MB`);
      const sha256 = await digest(upload.buffer);
      const type = datasetType(upload.name);
      await env.FILES.put(`batches/${batchId}/inputs/${upload.name}`, upload.buffer, {
        httpMetadata: { contentType: upload.contentType },
        customMetadata: { batchId, sha256, source: upload.source, originalName: upload.name, datasetType: type },
      });
      files.push({ name: upload.name, size: upload.buffer.byteLength, sha256, datasetType: type });
    }
    const manifest = { schema: "flujos.study-job", version: "1.0.0", batchId, status: "queued", createdAt: new Date().toISOString(), systemId: systemId || null, revision: revision || null, studies, files };
    await env.FILES.put(`batches/${batchId}/manifest.json`, JSON.stringify(manifest, null, 2), { httpMetadata: { contentType: "application/json" } });
    return Response.json({ ok: true, batchId, status: "queued", studies, files });
  } catch (error) {
    return Response.json({ ok: false, error: error instanceof Error ? error.message : "Carga rechazada" }, { status: 400 });
  }
}
