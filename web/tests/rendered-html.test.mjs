import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

async function render() {
  const workerUrl = new URL("../dist/server/index.js", import.meta.url);
  workerUrl.searchParams.set("test", `${process.pid}-${Date.now()}`);
  const { default: worker } = await import(workerUrl.href);
  return worker.fetch(new Request("http://localhost/", { headers: { accept: "text/html" } }), {
    ASSETS: { fetch: async () => new Response("Not found", { status: 404 }) },
  }, { waitUntil() {}, passThroughOnException() {} });
}

test("renderiza el portal de lotes y selección de estudios", async () => {
  const response = await render();
  assert.equal(response.status, 200);
  assert.match(response.headers.get("content-type") ?? "", /^text\/html\b/i);
  const html = await response.text();
  assert.match(html, /Flujo de potencia/);
  assert.match(html, /Cortocircuito/);
  assert.match(html, /Confiabilidad/);
  assert.match(html, /Evaluación PINN\/GNN/);
  assert.match(html, /Cargar y ejecutar estudios/);
  assert.match(html, /multiple=/);
});

test("mantiene alineados formatos de interfaz y API", async () => {
  const [page, route] = await Promise.all([
    readFile(new URL("../app/page.tsx", import.meta.url), "utf8"),
    readFile(new URL("../app/api/files/route.ts", import.meta.url), "utf8"),
  ]);
  for (const extension of ["dgs", "csv", "xlsx", "geojson", "gpkg", "zip", "mdb", "accdb"]) {
    assert.match(page, new RegExp(`\\.${extension}\\b`));
    assert.match(route, new RegExp(`\\b${extension}\\b`));
  }
  assert.match(route, /datasetType/);
  assert.match(route, /MAX_BYTES = 100 \* 1024 \* 1024/);
  for (const study of ["power_flow", "short_circuit", "reliability", "pinn_screening"]) {
    assert.match(page, new RegExp(`\\b${study}\\b`));
    assert.match(route, new RegExp(`\\b${study}\\b`));
  }
  assert.match(route, /flujos\.study-job/);
  assert.match(route, /status: "queued"/);
});
