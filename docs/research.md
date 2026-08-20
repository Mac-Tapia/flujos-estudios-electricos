# Investigación avanzada — título, aportes y alcance

## Título de tesis (propuesto)

**Marco híbrido Python–DIgSILENT PowerFactory para la planificación multiobjetivo de redes de transmisión y distribución: estudios eléctricos automatizados, NSGA-II–MCDM (TOPSIS/VIKOR) y clasificación de proyectos bajo criterios PIDE y PIT, con aplicación al SEIN**

### Variante corta (portada / índice)

**Planificación multiobjetivo de redes eléctricas mediante integración Python–PowerFactory, NSGA-II y clasificación de proyectos PIDE/PIT (COES–SEIN)**

### English title (abstract / indexing)

**A Hybrid Python–DIgSILENT PowerFactory Framework for Multi-Objective Transmission and Distribution Planning: Automated Power System Studies, NSGA-II–MCDM Ranking, and PIDE/PIT Project Classification — Application to Peru’s SEIN**

---

## Qué son PIDE y PIT

| Sigla | Nombre | Ámbito | Autoridad / marco | Qué clasifica este trabajo |
|-------|--------|--------|-------------------|----------------------------|
| **PIDE** | **Plan de Inversión en Distribución Eléctrica** | Redes de **distribución** | Criterios y metodología de planificación (MINEM) | **Proyectos** de distribución: *ampliación*, *refuerzo*, *mejoramiento* |
| **PIT** | **Plan de Inversiones de Transmisión** | Redes de **transmisión** (p. ej. SST/SCT; periodo tarifario tipo PIT 2025–2029) | **Osinergmin** (aprobación y fiscalización) | **Proyectos**/elementos: *línea*, *transformador*, *celda*, *compensación* (+ naturaleza expansión / refuerzo / modernización) |

- **PIDE** orienta la inversión en distribución eléctrica (crecimiento de demanda, calidad de servicio, refuerzo de MT/BT, etc.).
- **PIT** es el conjunto de instalaciones de transmisión que deben entrar en operación en un periodo de fijación de peajes/compensaciones (líneas, transformadores, celdas, compensación).
- En este repositorio la unidad de análisis de la tesis es la **clasificación de proyectos** de inversión (PIDE o PIT), sustentada por los estudios eléctricos — no la mera enumeración de obras sueltas.

Implementación: `decision_layer/pide.py`, `decision_layer/pit.py`, `decision_layer/investment_plans.py`.

---

## Aplicación a los estudios del proyecto

Los resultados de cada estudio alimentan indicadores (violaciones, loading, ENS, márgenes, etc.) que sostienen la clasificación de proyectos **PIDE** y/o **PIT**:

| Estudio | Módulo | Plan(es) | Rol en la clasificación de proyectos |
|---------|--------|----------|--------------------------------------|
| Flujo de potencia | `load_flow` | PIDE + PIT | Sobrecargas / tensiones → refuerzo o compensación |
| Cortocircuito | `short_circuit` | PIDE + PIT | Capacidad de equipos / celdas |
| Confiabilidad | `reliability` | PIDE + PIT | Mejoramiento (PIDE) o refuerzo/expansión (PIT) |
| Estabilidad | `stability` | **PIT** | Márgenes SEIN / transmisión |
| Protecciones | `protection_coordination` | PIDE + PIT | Coordinación asociada a proyectos de red |
| Planificación de red | `network_planning` | PIDE + PIT | Candidatos de proyecto a clasificar |
| Demanda | `demand` | **PIDE** | Drivers de ampliación en distribución |
| Ubicación de SE | `substation_siting` | **PIDE** | Proyectos de ampliación de distribución |
| Transferencia de carga | `load_transfer` | **PIDE** | Operación / mejoramiento en alimentadores |
| Evaluación de conexión | `connection_assessment` | **PIDE** | Nueva demanda → proyecto de ampliación/refuerzo |

Normativa de límites eléctricos (COES PR-08/PR-20, IEEE/IEC) se aplica de forma transversal vía `config/norms.yaml` y no sustituye a PIDE/PIT: **COES acota factibilidad técnica; PIDE/PIT clasifican el proyecto de inversión**.

---

## Problema de investigación

La planificación de expansión y refuerzo de redes (TEP/DEP) exige combinar muchos estudios con criterios económicos, normativos y de servicio. En la práctica, esos estudios viven en herramientas comerciales (p. ej. DIgSILENT PowerFactory) y la decisión multiobjetivo/multicriterio suele hacerse de forma manual o desacoplada, sin trazabilidad hacia la **clasificación de proyectos** de inversión según **PIDE** (distribución) y **PIT** (transmisión), ni hacia límites regulatorios locales (COES).

---

## Aportes de investigación avanzada

| # | Aporte | Evidencia en el repositorio |
|---|--------|-----------------------------|
| **A1** | **Puente reproducible** Python ↔ PowerFactory (conexión, escenarios, caché, orquestación de estudios) | `bridge/powerfactory_bridge.py`, `utils/detection.py` |
| **A2** | **Suite unificada de estudios** con exportación estructurada (CSV/JSON/Excel) como contrato hacia la decisión | `studies/*`, `export/` |
| **A3** | **Capa de decisión desacoplada del API COM**: consume resultados exportados; portable a CI y a otros backends futuros | `decision_layer/` (sin dependencia de PowerFactory) |
| **A4** | **Pipeline híbrido canónico** cribado de candidatos → NSGA-II (pesos / planes binarios) → TOPSIS/VIKOR + pesos AHP/CRITIC/entropy | `pipeline_mode=nsga2_topsis`, `mcdm/`, `evolutionary/` |
| **A5** | **Propuestas accionables** de refuerzo (catálogo + muestreo generativo + ranking) | `proposals.py`, `generative/` |
| **A6** | **Clasificación de proyectos PIDE y PIT** a partir de los estudios (ampliación/refuerzo/mejoramiento; elementos de transmisión) | `pide.py`, `pit.py`, `investment_plans.py`, `connection_assessment.py` |
| **A7** | **Normativa parametrizable** COES PR-08/PR-20 e IEEE/IEC como perfiles intercambiables | `config/norms.yaml`, `norms/` |
| **A8** | **Cierre geoespacial y en el modelo**: KML/mapa + materialización de propuestas en DigSILENT (variaciones/anotaciones) | `geo/`, `bridge/digsilent_drawing.py` |
| **A9** | **Extensiones ML/CNN/GNN** como módulos opcionales sobre la matriz de criterios (base para trabajo futuro physics-informed) | `decision_layer/ml|cnn|gnn/` |

---

## Preguntas de investigación (orientativas)

1. ¿Cómo automatizar de forma robusta la cadena *estudio eléctrico → indicadores → ranking multiobjetivo* sin acoplar la decisión al API propietario?
2. ¿Qué combinación NSGA-II + MCDM (TOPSIS/VIKOR + AHP/CRITIC) produce planes interpretables y trazables frente a solo optimización o solo ranking?
3. ¿Cómo clasificar **proyectos** de inversión según **PIDE** (distribución) y **PIT** (transmisión), de modo que cada estudio del paquete aporte evidencia usable en planificación institucional (SEIN / distribución)?
4. ¿Hasta qué punto ML/CNN/GNN aportan valor adicional sobre MCDM+NSGA-II cuando la topología real y la reevaluación en PowerFactory están disponibles?

---

## Fuera de alcance (explícito)

- Aprendizaje por refuerzo multiagente (MADRL) — documentado como fuera de alcance; ver `docs/bibliography.md`.
- Sustitución completa de PowerFactory por un motor open-source (posible extensión vía interfaz de backend).
- Validación regulatoria formal ante Osinergmin/COES (el software clasifica y aplica perfiles; no emite certificación ni aprueba un PIDE/PIT oficial).

---

## Caso de aplicación

- Proyecto DigSILENT de integración y pruebas: `MV Distribution Network`, usuario
  `Lenovo Legion` (configurable vía `.env` / `settings.yaml`). Los resultados de
  este modelo de ejemplo validan la integración; no representan por sí solos un
  expediente PIDE/PIT real.
- Escenarios de estudio (diagnóstico / alternativas) ordenables por configuración.
- Clasificación dual: distribución → **PIDE**; transmisión/SEIN → **PIT**.

---

## Madurez relativa de los aportes

| Bloque | Madurez | Nota |
|--------|---------|------|
| Bridge + estudios + export | Alta (operativa) | Acoplada a Windows/COM; mejorar abstracción |
| MCDM + NSGA-II + propuestas + clasificación de proyectos PIDE/PIT + normas | Alta (investigación aplicada) | Núcleo del aporte científico |
| Confiabilidad — enumeración analítica N-1/N-2 | Alta (operativa) | `run_state_enumeration`, Billinton/Allan |
| Confiabilidad — Monte Carlo secuencial | Media (nueva, 2026-08) | `run_monte_carlo_reliability`; opt-in vía `config/settings.yaml:reliability.monte_carlo`; validado con 5 tests sintéticos (sin PF); ver docs/bibliography.md #43, #69-72 |
| MCDM — VIKOR | Alta (corregido, 2026-08) | Bug real de signo en `vikor()` (criterios de costo) detectado por validación contra ZDT1/propiedades de dominancia y corregido; afectaba `pipeline_mode="nsga2_vikor"` en producción. Ver `mcdm/__init__.py` y tests/unit/test_mcdm_nsga2_validation.py |
| Siting de subestaciones — PSO | Media (nueva, 2026-08) | `_pso_refine_seeds`, opt-in vía `pso_refine`; nunca empeora a Lloyd (partícula-ancla); docs/bibliography.md #77 |
| ML / CNN / GNN | Media (extensible) | Física AC validada por dos formulaciones independientes; extracción auditable de topología/unidades y entrenamiento supervisado con gates implementados. Pendiente externo: capturar y validar suficientes muestras reales del modelo PowerFactory. |
| Pruebas de integración con PF real | Media, opt-in | 10 pruebas sobre inventario, restauración y nueve estudios; requieren que la sesión interactiva esté cerrada y una licencia local disponible. |

---

## Cómo citar este trabajo (borrador)

> *Marco híbrido Python–DIgSILENT PowerFactory para la planificación multiobjetivo de redes de transmisión y distribución… clasificación de proyectos bajo criterios PIDE y PIT…* Software `flujos` v0.1.0. Repositorio: `docs/architecture/overview.md`; bibliografía: `docs/bibliography.md`.
