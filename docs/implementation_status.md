# Estado de implementación

Actualizado: 2026-08-09.

## Objetivo del proyecto

Automatizar estudios eléctricos de PowerFactory, conservar su trazabilidad y
usar sus resultados completos para explorar alternativas NSGA-II/MCDM y
clasificar proyectos PIDE/PIT. PowerFactory sigue siendo la fuente de verdad
física; el software no sustituye la revisión técnica, regulatoria ni económica.

Modelo local de integración: `MV Distribution Network`, base de usuario
PowerFactory `Lenovo Legion`.

## Implementado y verificado offline

- Contrato único de resultados: `success`, `partial`, `failed`,
  `not_available` y `not_applicable`. Etiquetas legadas/desconocidas ya no se
  promueven silenciosamente a éxito.
- Calidad, cobertura, advertencias, errores, versiones y checksums explícitos.
- Gate de decisión: el ranking completo exige todos los criterios en todos los
  escenarios; el preliminar exige umbral de cobertura explícito. No se imputan
  criterios ausentes.
- La corrida histórica de 142 escenarios queda rechazada con cobertura 12.5%:
  solo contiene `load_flow`, por lo que genera ranking vacío.
- PR-08 por estado operativo: N-1 120%/120%; 135%/105% solo en situación
  excepcional; bandas de tensión/frecuencia y criterios dinámicos separados.
- Cortocircuito, confiabilidad, estabilidad, protecciones, demanda, siting,
  transferencia y planificación reportan ausencia/parcialidad sin afirmar
  cumplimiento no demostrado.
- Guard transaccional de estado PowerFactory y modo de pruebas sin creación de
  comandos/objetos (`allow_command_creation=False`).
- Evaluación económica auditable (CAPEX, OPEX, ENS, VAN y B/C) con gate de
  evidencia. El proxy de optimización está marcado como adimensional y nunca
  se interpreta como moneda.
- Comparador base/alternativa PowerFactory con detección de regresiones. Solo
  puede emitir `eligible_for_technical_review`; la aprobación automática
  permanece deshabilitada.
- Extracción GNN con cobertura, atributos y unidades verificadas; entrenamiento
  reproducible con gate de dataset y reevaluación obligatoria en ComLdf.
- Golden workflow: captura no revisada y aprobación humana explícita, con
  checksum previo a la revisión.
- Validación offline actual: 208 pruebas aprobadas, 10 pruebas PowerFactory
  opt-in omitidas, Ruff y mypy limpios, cobertura 63.82% (umbral CI: 50%).

## Validación externa pendiente

Estos puntos dependen del modelo/licencia o de datos técnicos reales; no deben
resolverse inventando valores:

1. Guardar y cerrar la sesión interactiva PowerFactory y ejecutar
   `scripts/run_pf_validation.py --extended` contra `MV Distribution Network`.
2. Capturar `data/reference/mv_distribution_network_golden.json` y someterlo a
   revisión técnica antes de aprobarlo con `scripts/approve_pf_golden.py`.
3. Completar/configurar en el modelo los comandos o datos que resulten
   `not_available`/`partial` (ComShc, ComRel, RMS, pares de protecciones, GPS,
   ties, según el diagnóstico real).
4. Generar una alternativa física trazable, volver a ejecutar todos los
   estudios y comparar base/alternativa con `scripts/reevaluate_plan.py`.
5. Llenar `templates/digsilent_data/investment_cost_catalog.csv` con costos,
   moneda, año base y fuentes aprobadas; sin ello el gate económico permanece
   `incomplete`.
6. Capturar suficientes Study Cases reales para entrenar/validar el surrogate
   GNN; si el modelo no alcanza el mínimo, el entrenamiento se rechaza.

## Criterio de cierre

Una alternativa solo puede pasar a revisión final cuando concurran: estudios
PowerFactory completos, ausencia de regresiones, mejora demostrada frente al
caso base, golden aprobado, evidencia económica completa y revisión humana.
