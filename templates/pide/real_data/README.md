# Archivos de entrada reales PIDE

Cada archivo conserva identificadores, unidades y fuente. No elimine columnas.
Use punto decimal, UTF-8 y una fila por observación. Los archivos vacíos son
plantillas: deben completarse antes de ejecutar PowerFactory.

- `metadata.csv`: una sola fila con empresa, año base y parámetros económicos.
- `systems.csv`: sistemas dentro de concesión/ZRT.
- `market_history.csv`: diez años completos por sistema, nivel, sector y mercado.
- `demand_drivers.csv`: variables socioeconómicas, electrificación futura y grandes consumidores.
- `losses.csv`: pérdidas técnicas/no técnicas de energía y potencia frente al VAD.
- `load_points.csv`: demandas en WGS84/UTM para densidad y planos.
- `assets.csv`: inventario, metrados, estado, seguridad y propietario.
- `network_topology.csv`: conectividad y capacidades.
- `protection_switching.csv`: ajustes, capacidad interruptiva y maniobra.
- `reliability.csv`: tasas, MTTR, clientes e interrupciones observadas.
- `scenarios.csv`: correspondencia exacta con Study Cases PowerFactory.
- `project_costs.csv`: cantidades, naturaleza, componente, costo unitario, año y fuente sin IGV.
- `projects.csv`: cartera detallada para años 04-07.
- `project_economics.csv`: O&M, pérdidas, calidad, beneficios y vida útil por proyecto.
- `budgets.csv`: disponibilidad anual obligatoria de los años 04, 05, 06 y 07.
- `long_term_alternatives.csv`: alternativas obligatorias 04, 08, 12, 16 y 20.
- `project_technical.csv`: especificaciones técnicas normalizadas por proyecto.
- `project_schedule.csv`: actividades, meses, responsables y precedencias del Gantt.
- `review.csv`: revisión profesional; no sustituye una firma digital externa.

Ejecute primero el validador. Ningún error se corrige mediante imputación.
