# Módulo de planeamiento y PIDE

Implementación conservadora de los artículos 5 al 18 de la norma de criterios y
metodología PIDE. El módulo no certifica ni aprueba expedientes: prepara cálculos,
evidencia y formatos para revisión técnica y regulatoria.

## Flujo obligatorio

1. Validación de diez años de historia comercial y fuentes.
2. Proyección anual desde el año 00 hasta el 20.
3. Densidad de carga WGS84/UTM en cuadrículas de 1000, 500 y 250 metros.
4. Inventario, estado, seguridad y metrados de instalaciones.
5. Diagnóstico normal y contingencia: MT/BT, pérdidas, cargabilidad,
   confiabilidad, protección y transferencia.
6. Alternativas de largo plazo para 04, 08, 12, 16 y 20.
7. Alternativas detalladas PIDE para 04, 05, 06 y 07.
8. Factibilidad técnica sin regresiones.
9. Costos eficientes desagregados, vida útil de 30 años, VAN, costo anual y TIR.
10. Priorización dentro del presupuesto anual.
11. Formatos 01-15 y manifiesto de entregables pendientes.

Reconectadores requieren estudio de confiabilidad, coordinación y capacidad
interruptiva. Reguladores requieren simulación temporal, flujo inverso, límites
térmicos y coordinación Volt/VAR. Un candidato sin esa evidencia se rechaza.

## Ejecución

```powershell
.\.venv\Scripts\python.exe scripts\run_pide_planning.py entrada.json `
  --output-dir outputs\pide
```

La estructura inicial está en `templates/pide/pide_input.example.json`. La salida
incluye `pide_result.json` y `pide_formatos_01_15.xlsx`.

## Estados

- `complete`: toda la evidencia calculable y todos los entregables existen.
- `incomplete`: faltan datos, estudios, fuentes, formatos o documentos.
- `invalid`: hay valores contradictorios, dominios inválidos o costos que no
  reconcilian.

`regulatory_approval` permanece siempre en `false` y
`requires_human_review` en `true`.

## Datos reales

Copie `templates/pide/real_data` a un directorio de trabajo y complete todos
los CSV. Cada número conserva una unidad explícita en el diccionario del módulo;
cada registro debe indicar su fuente. No se imputan datos ausentes.

```powershell
flujos pide-data --create-templates data\pide_real
flujos pide-data data\pide_real --report outputs\pide\data_validation.json
```

El paquete comprende:

- `metadata.csv`: empresa, año base, responsable, moneda, tasa y fuente.
- `systems.csv`: concesión, ZRT, sistema, topología y tensión.
- `market_history.csv`: diez años por sistema, nivel, sector y mercado.
- `load_points.csv`: demanda y coordenadas WGS84/UTM.
- `assets.csv`: inventario, metrado, antigüedad, conservación y seguridad.
- `network_topology.csv`: nodos, estados, fases y capacidades.
- `protection_switching.csv`: curvas, pickup, coordinación y maniobra.
- `reliability.csv`: tasas de falla, MTTR, clientes e interrupciones.
- `scenarios.csv`: enlace inequívoco con cada Study Case PowerFactory.
- `project_costs.csv`: cantidades y costos unitarios con fecha y fuente.
- `projects.csv`: proyectos PIDE detallados para años 04-07.
- `review.csv`: identidad profesional, decisión y archivo de firma externa.

## PowerFactory

Guarde y cierre cualquier sesión interactiva antes de ejecutar en modo engine.
Cada valor `pf_study_case` debe coincidir con una clave o nombre no ambiguo del
modelo. La ejecución restaura el Study Case original y produce resultados con
checksums de todos los archivos de entrada.

```powershell
flujos pide-powerfactory data\pide_real `
  --output outputs\pide\powerfactory_results.json
```

Se ejecutan flujo de carga, cortocircuito, confiabilidad, coordinación de
protecciones, cribado de planificación, demanda y transferencia. Un estudio
ausente, parcial o fallido deja el expediente incompleto.

## Revisión y firma profesional

Primero se congela el expediente mediante hashes:

```powershell
flujos pide-review package `
  outputs\pide\pide_result.json `
  outputs\pide\pide_formatos_01_15.xlsx `
  outputs\pide\pide_informe_integrado.pdf `
  outputs\pide\powerfactory_results.json `
  --output outputs\pide\review_manifest.json
```

Después el profesional revisa externamente el contenido y adjunta una firma
digital o archivo de evidencia de firma:

```powershell
flujos pide-review sign outputs\pide\review_manifest.json `
  --reviewer "Nombre del profesional" --license "CIP-00000" `
  --specialty "Ingeniería eléctrica" --organization "Empresa" `
  --decision approved --signature-file firma.p7s `
  --output outputs\pide\professional_review.json
```

El software verifica que ningún archivo cambió y conserva el hash de la firma.
No afirma validar criptográficamente la identidad, vigencia de colegiatura ni
competencia del firmante; esas verificaciones son externas y obligatorias.

## Ejecución integral con datos reales

```powershell
flujos pide-real data\pide_real --output-dir outputs\pide_real
```

El flujo valida referencias, fuentes, unidades, diez años de mercado, horizontes
04/08/12/16/20 y presupuestos 04-07; ejecuta los Study Cases declarados;
construye el plan y sus formatos; y genera `review_manifest.json` con SHA-256.
El expediente queda listo para revisión, pero no aprobado: el profesional
competente debe revisarlo y adjuntar su firma externa con `pide-review sign`.
