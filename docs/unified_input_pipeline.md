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

## Arquitectura de admisión por capas

La transferencia de bytes no equivale a disponer de un modelo eléctrico calculable. La interfaz y la API deben conservar estados separados y bloquear el avance cuando una capa no esté completa:

1. **Transferencia**: nombres seguros, extensiones, tamaño, hash y persistencia.
2. **Composición del paquete**: topología, cargas, catálogo de equipos y metadatos pertenecen al mismo sistema/revisión.
3. **Sintaxis del proveedor**: secciones y columnas declaradas se pueden leer sin pérdida.
4. **Semántica neutral**: cada equipo posee identidad, terminales, tensión, estado y parámetros eléctricos; no se inventan impedancias.
5. **Topología**: referencias existentes, identificadores únicos, islas intencionales y al menos una fuente por isla energizada.
6. **Preparación del solver**: unidades y bases convertidas, validación del estudio seleccionado y contrato inmutable versionado.
7. **Ejecución y resultados**: cada módulo consume una revisión concreta y produce artefactos independientes, permitiendo agregar módulos sin volver a transferir fuentes.

Para CYME ASCII, `RED_*.txt` aporta principalmente topología y coordenadas, mientras `CARGA_*.txt` aporta asociaciones/datos de carga. Ninguno reemplaza el catálogo de equipos que define tipos y parámetros. Por ello un par RED+CARGA sin catálogo debe quedar en `incomplete`, nunca en `received` listo para cálculo.

Esta separación sigue el propósito de interoperabilidad del CIM: una representación neutral con clases, atributos y relaciones entre recursos, no inferencias basadas solamente en nombres de archivo. Como referencias de diseño se usan:

- IEC 61970-301:2020, modelo CIM base: https://webstore.iec.ch/en/publication/62698
- IEC 61968-13:2021, perfiles de modelo de distribución para análisis: https://webstore.iec.ch/en/publication/34213
- Eaton CYME, guía de módulos y paquete base CYMDIST: https://www.eaton.com/content/dam/eaton/products/utility-and-grid-solutions/software-modules/eaton-cyme-power-system-analysis-software-modules-reference-guide-pa917005en.pdf
- EPRI OpenDSS, concepto de elementos de entrega/conversión y modelos auxiliares: https://opendss.epri.com/CircuitModelConcept.html
- EPRI OpenDSS, flujo de definición del circuito antes de resolver: https://opendss.epri.com/Workflow.html
- EPRI OpenDSS, intercambio CIM100/CDPSM: https://opendss.epri.com/CommonInformationModelCIM100.html
- GridLAB-D, arquitectura y módulos del simulador: https://github.com/gridlab-d/gridlab-d

Los productos comerciales se usan como referencia funcional, no como formato neutral interno. Los adaptadores de CYME y PowerFactory deben terminar en el mismo contrato versionado y auditable antes de que pandapower, GridLAB-D, PINN/GNN o cualquier módulo posterior pueda ejecutarse.

## Transformadores y simbología del unifilar

El CNE–Utilización, regla 010-008, exige mantener actualizado el esquema unifilar y usar la Norma DGE “Símbolos Gráficos en Electricidad”. La aplicación adopta esa norma peruana como perfil principal y usa IEC 60617 como referencia internacional complementaria:

- CNE–Utilización: https://cdn.www.gob.pe/uploads/document/file/898623/C%C3%B3digo_Nacional_de_Electricidad__Utilizaci%C3%B3n_.pdf
- RM 0091-2002-MEM, Norma DGE de terminología y símbolos: https://www.gob.pe/institucion/minem/normas-legales/108773-0091-2002-mem
- Norma DGE “Símbolos Gráficos en Electricidad”: https://cdn.www.gob.pe/uploads/document/file/5332125/4778732-r-m-nro-0285-78-em-dge.pdf
- IEC 60617, símbolos para diagramas: https://webstore.iec.ch/en/publication/2723
- IEC 60076-1, transformadores de potencia: https://webstore.iec.ch/en/publication/588

El dibujo diferencia transformador de dos, tres y cuatro devanados, transformador con devanado de compensación y conversor AC/DC. El número de devanados se conserva en `winding_count`; el terciario de compensación se identifica mediante `compensation_winding`; y la clase original DGS se conserva en `source_class` (`ElmTr2`, `ElmTr3`, `ElmTr4` o `ElmVsc`).

El símbolo no autoriza por sí solo un cálculo. Para cada devanado calculable se requieren como mínimo terminal/barra, tensión nominal, potencia asignada, conexión y datos de impedancia referidos a una base declarada. En transformadores multi-devanado deben conservarse las impedancias de ensayo entre pares o un equivalente estrella documentado. Si falta esa evidencia, el objeto puede dibujarse para completar el inventario, pero el contrato debe mantenerlo como no calculable y bloquear los módulos eléctricos que dependan de él.

## Política de motores abiertos e integración

FLUJOS tiene una política `open-source-only`: ningún cálculo ni función esencial puede depender de una licencia de ETAP, CYME, PowerFactory, HOMER Pro o MATLAB. Esos productos se emplean únicamente para comparar capacidades, flujos de usuario e interoperabilidad documentada públicamente.

El registro `flujos.capabilities` es la fuente única de verdad. La API `/capabilities` diferencia módulos `available` de módulos `planned` y declara los motores abiertos asignados. La arquitectura integrada queda organizada así:

- contrato y validación: Python, Pydantic/dataclasses, pandas y CIM como referencia semántica;
- red estacionaria: pandapower, GridLAB-D y OpenDSS;
- optimización y microrred: PyPSA y SciPy;
- sensibilidad: SALib/SciPy;
- grafos y confiabilidad: NetworkX/NumPy;
- aprendizaje: PyTorch;
- dinámica futura: OpenModelica;
- visualización y edición: React, SVG, Leaflet y GeoJSON.

Las referencias comerciales orientan la cobertura funcional: CYME y ETAP para estudios integrados de redes; PowerFactory para separación entre modelo y diagramas; HOMER Pro para el ciclo simulación–optimización–sensibilidad; MATLAB/Simscape para composición de modelos. Los algoritmos propietarios no se reproducen. Cada capacidad se implementa con formulación documentada, pruebas reproducibles y motor abierto reemplazable.
