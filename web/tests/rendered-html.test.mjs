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
  assert.match(html, /Cargar archivos/);
  assert.match(html, /Ejecutar estudios/);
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

test("ofrece exportación eléctrica DGS para PowerFactory", async () => {
  const [map, diagram, exporter] = await Promise.all([
    readFile(new URL("../app/MapViewer.tsx", import.meta.url), "utf8"),
    readFile(new URL("../app/ElectricalSingleLine.tsx", import.meta.url), "utf8"),
    readFile(new URL("../app/dgsExport.ts", import.meta.url), "utf8"),
  ]);
  assert.match(map, /DGS: alimentador activo/);
  assert.match(map, /DGS: seleccionados/);
  assert.match(map, /DGS: toda la red cargada/);
  assert.doesNotMatch(diagram, /Exportar.*DGS/);
  for (const dgsClass of ["General", "ElmNet", "ElmTerm", "ElmLne", "TypLne", "ElmTr2", "TypTr2", "ElmLod", "ElmXnet", "StaCubic", "ElmCoup", "ElmGenstat", "IntGrfnet", "IntGrf", "IntGrfcon"]) {
    assert.match(exporter, new RegExp(`add\\("${dgsClass}"`));
  }
  assert.match(exporter, /modelo-electrico\.dgs/);
  assert.match(exporter, /fold_id\(p\)/);
  assert.match(exporter, /typ_id\(p\)/);
  assert.match(exporter, /barra inexistente/);
  assert.match(exporter, /options\.feederId/);
  assert.match(map, /\{ feederIds \}/);
  assert.match(exporter, /options\.feederIds/);
  assert.match(map, /exportVisibleFeeders/);
  assert.match(map, /exportCompleteMap/);
  assert.match(map, /const setActiveFeeder = selectOnlyFeeder/);
  assert.match(map, /item\.id !== feederId/);
  assert.match(map, /toda la red cargada/i);
});

test("desmonta Leaflet sin dejar transiciones de zoom pendientes", async () => {
  const map = await readFile(new URL("../app/MapViewer.tsx", import.meta.url), "utf8");
  assert.match(map, /zoomAnimation: false/);
  assert.match(map, /fadeAnimation: false/);
  assert.match(map, /markerZoomAnimation: false/);
  assert.match(map, /scrollWheelZoom: false/);
  assert.match(map, /fitBounds\(bounds\.pad\(0\.12\), \{ animate: false \}\)/);
  assert.match(map, /map\.stop\(\)/);
  assert.match(map, /map\.remove\(\)/);
  assert.match(map, /cancelAnimFrame\(pendingCanvas\._redrawRequest\)/);
  assert.match(map, /canvasRenderer\.remove\(\)/);
  assert.match(map, /wheel\.disable\(\)/);
  assert.match(map, /map\.dragging\.disable\(\)/);
  assert.match(map, /clearTimeout\(wheel\._timer\)/);
  assert.match(map, /\}, \[visibleData, editable, feeders\]\)/);
  assert.doesNotMatch(map, /\[visibleData, editable, tool, activeFeeder, lineStart\]/);
  assert.match(map, /toolRef\.current/);
  assert.match(map, /lineStartRef\.current/);
});

test("no presenta sobrecargas como definitivas sin ampacidades verificadas", async () => {
  const page = await readFile(new URL("../app/page.tsx", import.meta.url), "utf8");
  assert.match(page, /thermal_ratings_verified === false/);
  assert.match(page, /Evaluación térmica pendiente/);
});

test("mantiene PIDE como estudio independiente", async () => {
  const page = await readFile(new URL("../app/page.tsx", import.meta.url), "utf8");
  assert.match(page, /if \(study === "pide"\) return \["pide"\]/);
  assert.match(page, /current\.filter\(\(item\) => item !== "pide"\)/);
  assert.match(page, /PIDE debe ejecutarse como lote JSON independiente/);
  assert.match(page, /Seleccionar estudios compatibles/);
  assert.match(page, /setStudies\(\["power_flow", "pinn_screening"\]\)/);
});
