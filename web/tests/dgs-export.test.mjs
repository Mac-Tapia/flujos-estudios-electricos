import assert from "node:assert/strict";
import test from "node:test";
import { serializeDgs } from "../app/dgsExport.ts";

function feature(id, element_type, geometry, properties = {}) {
  return { type: "Feature", id, geometry, properties: { id, name: id, element_type, feeder_id: "F1", in_service: true, ...properties } };
}

function tables(dgs) {
  const result = new Map();
  let current = "";
  for (const line of dgs.split(/\r?\n/)) {
    if (line.startsWith("$$")) { current = line.slice(2).split(";")[0]; result.set(current, []); }
    else if (current && line.startsWith("  ")) result.get(current).push(line.trim().split(";"));
  }
  return result;
}

test("exporta solo el alimentador activo con topología y coordenadas DGS válidas", () => {
  const network = {
    type: "FeatureCollection",
    feeders: [{ id: "F1", source_node: "B1" }, { id: "F2", source_node: "B9" }],
    features: [
      feature("B1", "external_grid", { type: "Point", coordinates: [-73.25, -3.75] }, { nominal_kv: 22.9 }),
      feature("B2", "bus", { type: "Point", coordinates: [-73.24, -3.76] }, { nominal_kv: 22.9 }),
      feature("CABLE_1", "cable", { type: "LineString", coordinates: [[-73.25, -3.75], [-73.245, -3.755], [-73.24, -3.76]] }, { from_bus: "B1", to_bus: "B2", length_km: 1.2 }),
      feature("TRD_1", "distribution_transformer", { type: "Point", coordinates: [-73.24, -3.76] }, { bus: "B2", sn_kva: 100, vn_hv_kv: 22.9, vn_lv_kv: 0.4 }),
      feature("LOAD_1", "load", { type: "Point", coordinates: [-73.24, -3.76] }, { bus: "B2", p_mw: 0.07, q_mvar: 0.02 }),
      feature("B9", "external_grid", { type: "Point", coordinates: [-74, -4] }, { feeder_id: "F2", nominal_kv: 10 }),
      feature("B10", "bus", { type: "Point", coordinates: [-74.1, -4.1] }, { feeder_id: "F2", nominal_kv: 10 }),
      feature("L_F2", "line", { type: "LineString", coordinates: [[-74, -4], [-74.1, -4.1]] }, { feeder_id: "F2", from_bus: "B9", to_bus: "B10" }),
      feature("TIE_12", "line", { type: "LineString", coordinates: [[-73.24, -3.76], [-74.1, -4.1]] }, { feeder_id: "tie", network_role: "tie", from_bus: "B2", to_bus: "B10", from_feeder_id: "F1", to_feeder_id: "F2", in_service: false }),
    ],
  };
  const dgs = serializeDgs(network, { feederId: "F1" });
  const parsed = tables(dgs);
  assert.match(dgs, /\$\$General;ID\(a:40\);Descr\(a:40\);Val\(a:40\)/);
  assert.match(dgs, /\r\n  1;Version;5\.0\r\n/, "PowerFactory localiza Version en la columna Descr");
  assert.doesNotMatch(dgs, /Version;DGS-Version;5\.0/);
  assert.match(dgs, /\$\$ElmNet;ID\(a:40\)/);
  assert.match(dgs, /fold_id\(p\)/);
  assert.match(dgs, /typ_id\(p\)/);
  assert.match(dgs, /\$\$IntGrfnet;/);
  assert.match(dgs, /\$\$IntGrf;/);
  assert.match(dgs, /\$\$IntGrfcon;/);
  assert.match(dgs, /rX:SIZEROW\(i\).*rY:SIZEROW\(i\)/, "los vectores gráficos deben declarar su longitud como exige PowerFactory");
  assert.match(dgs, /Mapa geografico de alimentadores/);
  assert.match(dgs, /PointTerm/);
  assert.doesNotMatch(dgs, /TermStrip/, "los nodos GIS no deben convertirse en barras horizontales grandes");
  assert.doesNotMatch(dgs, /FID\(|OP\(|\$\$Matrix/);
  assert.match(dgs, /CABLE_1/);
  assert.match(dgs, /TRD_1/);
  assert.match(dgs, /LOAD_1/);
  assert.doesNotMatch(dgs, /L_F2|B9|B10/);
  const terminalIds = new Set(parsed.get("ElmTerm").map((row) => row[0]));
  const objectIds = new Set([...parsed.entries()].filter(([name]) => name.startsWith("Elm") && name !== "ElmTerm").flatMap(([, rows]) => rows.map((row) => row[0])));
  for (const cubic of parsed.get("StaCubic")) {
    assert.ok(terminalIds.has(cubic[2]), `barra no exportada: ${cubic[2]}`);
    assert.ok(objectIds.has(cubic[4]), `equipo no exportado: ${cubic[4]}`);
    assert.match(cubic[3], /^[01]$/, "obj_bus debe indicar el lado eléctrico");
  }
  const lineCubicles = parsed.get("StaCubic").filter((row) => row[4] === parsed.get("ElmLne")[0][0]);
  assert.deepEqual(lineCubicles.map((row) => row[3]).sort(), ["0", "1"]);
  const lineGraphic = parsed.get("IntGrf").find((row) => row[5] === parsed.get("ElmLne")[0][0]);
  assert.ok(lineGraphic, "cada línea debe tener representación gráfica");
  assert.ok(parsed.get("ElmTerm").every((row) => /^B_\d+$/.test(row[1])), "las barras deben usar rótulos compactos");
  assert.ok(parsed.get("ElmLne").every((row) => /^L_\d+$/.test(row[1])), "las líneas deben usar rótulos compactos");
  assert.equal(parsed.get("ElmTerm")[0][3], "B1", "el nombre original de la barra debe conservarse");
  assert.equal(parsed.get("ElmLne")[0][4], "CABLE_1", "el nombre original de la línea debe conservarse");
  assert.ok(parsed.get("IntGrf").every((row) => /^GRF_\d{6}$/.test(row[1])), "PowerFactory exige loc_name gráfico no vacío, válido y único");
  assert.ok(parsed.get("IntGrf").every((row) => row[8] === "0.08" && row[9] === "0.08"), "todos los símbolos deben compartir una escala GIS pequeña");
  assert.equal(parsed.get("IntGrfcon").filter((row) => row[2] === lineGraphic[0]).length, 2, "la línea gráfica debe conectarse a sus dos barras");
  const loadGraphic = parsed.get("IntGrf").find((row) => row[5] === parsed.get("ElmLod")[0][0]);
  const loadConnection = parsed.get("IntGrfcon").find((row) => row[2] === loadGraphic[0]);
  assert.equal(loadConnection[3], "3");
  assert.equal(loadConnection[7], "3");
  assert.notDeepEqual([loadConnection[4], loadConnection[8]], [loadConnection[6], loadConnection[10]], "la carga debe quedar separada visualmente y conectada al nodo");
  const multiple = serializeDgs(network, { feederIds: ["F1", "F2"] });
  assert.match(multiple, /CABLE_1/);
  assert.match(multiple, /L_F2/);
  assert.match(multiple, /TIE_12/, "debe conservar el amarre entre alimentadores seleccionados");
  const complete = serializeDgs(network);
  assert.match(complete, /CABLE_1|L_F2/);
});

test("rechaza alimentadores con referencias eléctricas rotas", () => {
  const network = { type: "FeatureCollection", feeders: [{ id: "F1", source_node: "B1" }], features: [
    feature("B1", "external_grid", { type: "Point", coordinates: [-73, -3] }),
    feature("L1", "line", { type: "LineString", coordinates: [[-73, -3], [-73.1, -3.1]] }, { from_bus: "B1", to_bus: "NO_EXISTE" }),
  ] };
  assert.throws(() => serializeDgs(network, { feederId: "F1" }), /barra inexistente/);
});
