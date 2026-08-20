# Importación de datos faltantes a DigSILENT PowerFactory

Plantillas para cargar en el proyecto **BD PI 25-29 SEIN-GRT - AD08** los datos
que hoy dejan ComRel (SAIDI/SAIFI/ENS = 0) y la proyección de demanda incompleta.

Prioridad P0: **confiabilidad** + **demanda**. Las islas con U=0 no se
corrigen por CSV (topología / fuera de servicio / slack); no hay plantilla para eso.

## Archivos

| Archivo | Gap que cierra | Objetos PF |
|---------|----------------|------------|
| `reliability_assets.csv` | λ, MTTR / duración de falla | ElmLne, ElmTr2, ElmTr3, … |
| `reliability_load_points.csv` | clientes / peso / prioridad para índices | ElmLod |
| `load_points_siting.csv` | lat/lon/P para ubicación SE (Voronoi) | — (offline o fallback) |
| `connection_requests.csv` | Nueva carga: potencia, factor de carga, nodo, año | ElmLod (crear/actualizar) |
| `demand_loads.csv` | P/Q setpoint y factor de escala en cargas | ElmLod |
| `demand_growth.csv` | factor de crecimiento por año (aprox. vía `scale`) | ElmLod (lote) |
| `investment_cost_catalog.csv` | CAPEX/OPEX y beneficios auditables para gate PIDE/PIT | — (offline) |
| `digsilent_data_templates.xlsx` | mismas hojas en un solo Excel | — |

También puede usarse `.xlsx` / `.xls` con las mismas columnas (primera hoja, o
nombre de hoja = tipo de import).

## Unidades

| Campo | Unidad | Notas |
|-------|--------|-------|
| `failure_rate` | 1/año | Frecuencia de falla (λ). En PF suele mapear a `nfail` / `fout` / `lam`. |
| `mttr_h` / `outage_duration_h` | horas | Tiempo medio de reparación / duración de interrupción. |
| `unavailability` | p.u. (0–1) | Solo si el atributo existe en su versión PF. |
| `customers` / `weight` | adimensional | Nº de clientes o peso relativo del load point. |
| `priority` | entero | Prioridad (menor = más crítico, según convención del modelo). |
| `p_mw` / `q_mvar` | MW / Mvar | Setpoints `plini` / `qlini` (no resultados `m:P`). |
| `scale` / `growth_factor` | adimensional | Multiplicador de carga (1.0 = base). |

## Columnas

### 1. reliability_assets.csv

| Columna | Obligatoria | Descripción |
|---------|-------------|-------------|
| `pf_name` | sí | `loc_name` exacto o ruta completa (`GetFullName`) |
| `pf_class` | sí | `ElmLne`, `ElmTr2`, `ElmTr3`, `ElmCoup`, … |
| `failure_rate` | recomendada | λ [1/año] |
| `mttr_h` | recomendada | MTTR [h] |
| `outage_duration_h` | no | Si `mttr_h` vacío, se usa este valor |
| `unavailability` | no | 0–1 |
| `write_target` | no | `element` (default) o `type` (TypLne / typ_id) |
| `notes` | no | Texto libre |

Ejemplo:

```csv
pf_name,pf_class,failure_rate,mttr_h,outage_duration_h,unavailability,write_target,notes
L-220-CHI-MOQ,ElmLne,0.12,8,,,element,Tasa típica 220 kV
TR-SE-A-T1,ElmTr2,0.05,24,,,element,
L-138-NORTE,ElmLne,0.2,,12,,type,Escribir en TypLne
```

### 2. reliability_load_points.csv

| Columna | Obligatoria | Descripción |
|---------|-------------|-------------|
| `pf_name` | sí | Nombre o ruta de `ElmLod` |
| `customers` | recomendada | Nº de clientes |
| `weight` | no | Si no hay `customers`, se usa como peso |
| `priority` | no | Prioridad del punto de carga |
| `notes` | no | |

Ejemplo:

```csv
pf_name,customers,weight,priority,notes
LOD-IQUITOS-01,1250,,1,Centro urbano
LOD-MINA-SUR,,80,2,Peso relativo sin # clientes
Carga SE Norte,500,,1,
```

### 3. demand_loads.csv

| Columna | Obligatoria | Descripción |
|---------|-------------|-------------|
| `pf_name` | sí | Nombre o ruta ElmLod |
| `p_mw` | recomendada | Potencia activa [MW] → `plini` |
| `q_mvar` | no | Reactiva [Mvar] → `qlini` |
| `scale` | no | Factor de escala |
| `growth_factor` | no | Alias de `scale` si `scale` vacío |
| `year` | no | Metadato / filtro documental |
| `scenario` | no | Metadato (p.ej. AvMax) |
| `notes` | no | |

Ejemplo:

```csv
pf_name,p_mw,q_mvar,scale,growth_factor,year,scenario,notes
LOD-IQUITOS-01,12.5,3.1,,,2025,DIAGNOSTICO,
LOD-MINA-SUR,4.0,1.0,1.08,,2030,AvMax,Escala +8%
```

### 4. demand_growth.csv (opcional)

Aplica un factor a **todas** las ElmLod relevantes (o a las que coincidan con
`apply_to`). No crea Operation Scenarios DigSILENT; solo escribe `scale` /
`pscale` cuando el API lo permite.

| Columna | Obligatoria | Descripción |
|---------|-------------|-------------|
| `year` | sí | Año de horizonte (metadato; filtrable con CLI) |
| `scenario` | no | Nombre de escenario |
| `growth_factor` | recomendada | Factor global (p.ej. 1.05) |
| `p_scale` | no | Escala solo P si el attr existe |
| `q_scale` | no | Escala solo Q |
| `apply_to` | no | `all` (default) o substring de `loc_name` |
| `notes` | no | |

Ejemplo:

```csv
year,scenario,growth_factor,p_scale,q_scale,apply_to,notes
2026,AvMax,1.03,,,all,+3% sobre base
2030,AvMax,1.15,,,LOD-IQUITOS,Solo cargas Iquitos
```

## Cómo mapear nombres al modelo SEIN

1. Active el Study Case (p.ej. DIAGNOSTICO / año).
2. En PowerFactory: clic derecho → *Copy Full Name* del elemento, o use
   `loc_name` si es único en objetos relevantes del cálculo.
3. Exporte un inventario con el probe / estudio `demand` y copie nombres desde
   `records[].element`.
4. Evite ambigüedad: si hay homónimos, use la ruta completa en `pf_name`.

El importador resuelve en este orden:

1. Coincidencia exacta de `GetFullName()` / path.
2. `loc_name` exacto dentro de `GetCalcRelevantObjects(pf_class)`.
3. `loc_name` case-insensitive (warning si hay múltiples → se salta).

## Orden de carga recomendado

1. `reliability_assets.csv` — tasas y MTTR en líneas/trafos.
2. `reliability_load_points.csv` — clientes/pesos en cargas.
3. `demand_loads.csv` — P/Q (y scale puntual).
4. `demand_growth.csv` — solo si necesita un factor masivo por año.

Active antes el Study Case correcto (`--filter` / `--scenario-index`).

## Flujo operativo

```text
1. Rellenar plantillas con datos reales (COES / GRT / históricos de falla).
2. Dry-run (valida columnas y resuelve objetos, NO escribe):

   python scripts/import_digsilent_data.py --dry-run \
     --reliability-assets templates/digsilent_data/reliability_assets.csv \
     --reliability-loads templates/digsilent_data/reliability_load_points.csv \
     --demand templates/digsilent_data/demand_loads.csv \
     --filter DIAGNOSTICO

3. Import real (sin --dry-run). Revisar outputs/json/import_digsilent_report.json
   (written / not_found / failed / skipped / warnings).

4. Verificar estudios:

   python scripts/probe_powerfactory.py --studies load_flow reliability demand \
     --filter DIAGNOSTICO
```

Tras un import exitoso de confiabilidad, `reliability.model_probe.n_lines_with_failure_attrs`
debería ser > 0. Tras demanda, `demand` debe mostrar `p_set_mw` / `scale` actualizados.

## Validaciones que hace el código

- Columnas obligatorias presentes.
- `failure_rate`, `mttr_h`, `p_mw`, etc. numéricos si no vacíos.
- Objeto encontrado antes de escribir.
- Atributo PF existe (`HasAttribute` / getattr seguro); si no, **warning** y
  cuenta en `failed` o `skipped` — **nunca** se reporta `written` sin verificar.
- `--dry-run`: igual de validación/resolución, cero escrituras.

## Limitaciones (API DigSILENT)

| Tema | Estado |
|------|--------|
| Atributos Rel* exactos (`nfail`, `fout`, `lam`, `mttr`, `tout`, …) | Se prueban candidatos; el nombre real depende de la versión PF 2024 / licencia Reliability. |
| Load points formales de ComRel (carpetas RelLod / SetRel) | No se crean objetos Rel* automáticamente; solo se escriben attrs en ElmLod. |
| Operation Scenarios de demanda | No se editan vía esta plantilla; `demand_growth` solo escala ElmLod. |
| Islas U=0 | Fuera de alcance CSV. |
| Guardar proyecto | El import escribe en memoria del proyecto activo; guarde en GUI o API si su flujo lo requiere. |

## Atributos PF candidatos (escritura)

Documentados en código (`src/flujos/bridge/data_import.py`). Primer atributo
escribible y verificable gana:

- Falla: `nfail`, `fout`, `lam`, `failrate`
- Reparación: `mttr`, `tout`, `dur`, `trepair`
- Clientes: `ciNCust`, `nCust`, `ncust`
- Prioridad: `ciPrio`, `priority`, `iprio`
- Demanda: `plini`, `qlini`, `scale`, `pscale`, `qscale`

## Solicitudes de nueva carga (connection_requests.csv)

| Columna | Obligatoria | Descripción |
|---------|-------------|-------------|
| `name` | sí | Nombre de la nueva carga / ElmLod |
| `p_mw` | sí | Potencia nominal [MW] |
| `load_factor` | no | Factor de carga (default 1.0). P efectiva = p_mw × load_factor |
| `bus` | sí | `loc_name` del nodo `ElmTerm` de conexión |
| `year` | sí | Año de conexión (p. ej. 2026) |
| `q_mvar` | no | Si vacío, se estima con cosφ≈0.9 |
| `feeder` | no | Alimentador de referencia |
| `notes` | no | |

Flujo completo:

```bash
python scripts/run_connection_assessment.py ^
  --requests templates/digsilent_data/connection_requests.csv ^
  --filter DIAGNOSTICO --limit 6
```

El diagnóstico clasifica obras como **refuerzo**, **ampliación** o **mejoramiento** (PIDE)
e indica el año sugerido de implementación.

## Catálogo económico PIDE/PIT

`investment_cost_catalog.csv` se une a los candidatos por la clave exacta
`(element, action)`. La plantilla está intencionalmente vacía: el sistema no
incorpora costos típicos ni convierte `investment_proxy` a moneda.

Para que una acción alcance estado `complete` deben informarse CAPEX, OPEX anual,
moneda, año base de precios, horizonte, tasa de descuento y fuente de costos. Además,
debe existir un beneficio anual monetizado con fuente: `annual_other_benefit`, o la
pareja `annual_ens_avoided_mwh` + `ens_value_per_mwh`. La tasa se expresa como
fracción (`0.10` = 10 %). Importes, ENS y valores unitarios deben ser no negativos.

Estados del gate:

- `complete`: cálculo auditable y elegible para decisión de inversión.
- `incomplete`: faltan campos o fuentes; puede haber métricas parciales, pero no
  habilita una recomendación.
- `invalid`: hay valores no numéricos, negativos o fuera del dominio permitido.

Véase `docs/economic_evaluation.md` para fórmulas y ejemplos de uso.
