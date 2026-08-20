# Contrato único de entrada

Los módulos de cálculo no deben consumir directamente exportaciones de proveedor. El flujo obligatorio es:

```text
GIS / IGEA / CYME / PowerFactory / Excel / CSV
                    ↓
 clasificación + lectura + trazabilidad SHA-256
                    ↓
 verificación system_id + revision (bloqueo ante mezcla)
                    ↓
 data/processed/unified_model.json
                    ↓
adaptador neutral → pandapower / GridLAB-D / PINN
```

## Identidad del lote

Cada tabla debe declarar un identificador de sistema y revisión mediante columnas reconocidas (`system_id`, `sistema_id`, `network_id`, `revision` o `version`). Si la fuente no las contiene, se proporcionan explícitamente una sola vez para todo el lote:

```powershell
flujos consolidate data/raw/buses.csv data/raw/loads.xlsx data/raw/gis.zip `
  --system-id RED-IQUITOS --revision 2026-R03 `
  --output data/processed/unified_model.json
```

Una discrepancia entre cualquier archivo, hoja o tabla detiene la operación. `--allow-incomplete` solo genera un informe de diagnóstico con `ready_for_modules=false`; no habilita la simulación.

## Identificación empresarial y espacial

Si no existe `system_id`, puede derivarse una identidad reproducible a partir de:

- empresa (`empresa`, `company`, `utility`, `concesionaria`);
- tipo de empresa (`tipo_empresa`, `company_type`, `utility_type`);
- lugar (`distrito`, `provincia`, `departamento`, `localidad`, `region`);
- coordenadas UTM (`easting`/`northing`, `utm_e`/`utm_n`, `este`/`norte`);
- CRS mediante `epsg`, o mediante `utm_zone` y `hemisphere`.

Ejemplo mínimo para Perú, zona 18 sur:

```csv
empresa,tipo_empresa,distrito,revision,easting,northing,epsg,bus
Electro Selva,distribuidora,Iquitos,R4,694000,9585000,32718,B1
```

El identificador automático tiene la forma `AUTO-<EMPRESA>-<HUELLA>`. La huella incorpora toda la evidencia empresarial y espacial, por lo que es reproducible para el mismo lote. El resultado conserva empresa, actividad, lugares, CRS, centroide y límites UTM.

Las coordenadas deben cumplir el dominio UTM (`100000 ≤ easting ≤ 900000`, `0 ≤ northing ≤ 10000000`). Tener solo easting/northing no permite determinar un lugar mundial: se exige zona y hemisferio o EPSG. También se bloquean CRS diferentes, empresas incompatibles o una extensión espacial superior a 250 km para revisión manual.

## Contrato producido

El JSON contiene versión de esquema, sistema, revisión, fuentes, tamaño, familia, SHA-256, datasets normalizados, errores y una huella del contenido completo. Los consumidores deben abrirlo mediante `flujos.ingestion.load_unified_model`, que rechaza contratos alterados o no aptos.

Formatos estructurados actuales: CSV, TXT delimitado, XLS/XLSX, JSON, GeoJSON, XML, DGS ASCII/XML, GeoPackage y ZIP seguro. MDB/ACCDB requieren exportación CYME a uno de esos formatos o un adaptador ODBC específico del ambiente; aceptar el binario sin poder interpretarlo no se considera una conversión válida.

## Ejecución completamente abierta

Después de consolidar, el comando predeterminado no utiliza PowerFactory:

```powershell
flujos run --input data/processed/unified_model.json `
  --output outputs/json/open_study_result.json
```

El adaptador reconoce tablas de barras, líneas, transformadores, cargas, generadores y fuentes/slack mediante nombres y alias de columnas. Antes del cálculo verifica identificadores únicos, referencias, parámetros positivos y conexión de cada barra con un slack.

La ejecución realiza:

1. flujo AC con pandapower;
2. flujo trifásico balanceado con GridLAB-D;
3. comparación independiente de tensiones y ángulos;
4. generación de matriz `Ybus`, inyecciones P/Q en pu y orden de barras para PINN/GNN;
5. salida única `flujos.open-study-result` con `production_ready=true` solo si ambos solvers convergen y coinciden dentro de tolerancias.

PowerFactory permanece aislado como compatibilidad histórica mediante `flujos powerfactory-run`; no interviene en `flujos run`.
