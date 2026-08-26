# flujos

Plataforma abierta de estudios eléctricos con **pandapower + GridLAB-D + PINN/GNN** y capa de decisión multiobjetivo/multicriterio para planificación de redes de distribución y transmisión. PowerFactory queda como conector legado opcional y no participa en el flujo predeterminado.

**Tesis / aportes:** ver [`docs/research.md`](docs/research.md) — *Marco híbrido Python–PowerFactory, NSGA-II–MCDM y clasificación de proyectos **PIDE** (distribución) / **PIT** (transmisión)*.

Estado técnico y pendientes activos: [`docs/implementation_status.md`](docs/implementation_status.md).

Los resultados usan estados explícitos (`success`, `partial`, `failed`,
`not_available`, `not_applicable`). Un ranking offline es apoyo a la decisión y
requiere reevaluación en PowerFactory antes de aprobar una inversión.

El ranking completo se bloquea si falta cualquier estudio configurado. El modo
preliminar es opt-in y exige declarar una cobertura mínima; no se imputan
criterios ausentes.

### PIDE y PIT (definición breve)

| | **PIDE** | **PIT** |
|---|----------|---------|
| Significado | Plan de Inversión en Distribución Eléctrica | Plan de Inversiones de Transmisión |
| Ámbito | Distribución | Transmisión (p. ej. periodo 2025–2029) |
| Clasificación de proyectos | Ampliación / refuerzo / mejoramiento | Línea / TR / celda / compensación |

Los estudios del paquete alimentan esa clasificación (detalle en `docs/research.md`).

Modelo de integración PowerFactory: `MV Distribution Network`, base de usuario
`Lenovo Legion` (configurable mediante `.env`).

## Estudios soportados

| Estudio | API / comando | Módulo |
|---------|---------------|--------|
| Flujo de potencia | `ComLdf` | `studies/load_flow.py` |
| Cortocircuito | short-circuit | `studies/short_circuit.py` |
| Confiabilidad | `ComRel` + composiciones N-k / estados | `studies/reliability.py` |
| Estabilidad | RMS + colapso PV/QV | `studies/stability.py` |
| Protecciones / COES | coordinación | `studies/protection.py` |
| Optimización de red | planificación | `studies/network_planning.py` |
| Ubicación SE distribución | Voronoi + densidad de carga | `studies/substation_siting.py` |
| Transferencia de carga | anillo → seccionamiento → radial A↔B | `studies/load_transfer.py` |

### Solver abierto y PINN/GNN

El núcleo admite un modelo eléctrico neutral, pandapower y GridLAB-D para flujo
AC y validación cruzada. Para instalar todas las capacidades Python abiertas:

```powershell
pip install -r requirements-all.txt
# equivalente editable:
pip install -e ".[all,dev]"
```

La pérdida physics-informed combina error supervisado y residuos AC de
Kirchhoff. La PINN/GNN solo realiza screening y nunca autoriza inversiones.
Véase [`docs/open_solver_pinn_architecture.md`](docs/open_solver_pinn_architecture.md).

### Entrada única multiformato

Antes de ejecutar módulos, las exportaciones GIS/IGEA, CYME, PowerFactory y las
tablas Excel/CSV se califican y consolidan en un contrato limpio y auditable:

```powershell
flujos consolidate data/raw/buses.csv data/raw/modelo.xlsx data/raw/gis.zip `
  --system-id RED-IQUITOS --revision 2026-R03
```

El proceso bloquea automáticamente archivos de otro sistema o revisión y genera
`data/processed/unified_model.json`. Detalle y formatos en
[`docs/unified_input_pipeline.md`](docs/unified_input_pipeline.md).

### Evaluación de nueva carga (PIDE)

Plantilla: `templates/digsilent_data/connection_requests.csv`
(`name`, `p_mw`, `load_factor`, `bus`, `year`).

```bash
python scripts/run_connection_assessment.py --requests templates/digsilent_data/connection_requests.csv --filter DIAGNOSTICO --limit 6
```

Importa/crea la carga en DigSILENT, corre estudios y diagnostica viabilidad por año con obras clasificadas como **refuerzo / ampliación / mejoramiento** (PIDE).


## Estructura del repositorio

```text
flujos/
├── .github/                 # CI, plantillas de issues
├── config/                  # Configuración del proyecto (sin secretos)
├── data/
│   ├── raw/                 # Entradas crudas
│   ├── processed/           # Datos procesados
│   └── reference/           # Casos base validados (golden)
├── docs/                    # Documentación
├── notebooks/               # Exploración / análisis ad-hoc
├── outputs/
│   ├── excel/               # Exportaciones .xlsx
│   ├── csv/
│   ├── json/
│   └── logs/
├── scripts/                 # setup_env, detect, run_all_studies
├── requirements*.txt        # Dependencias pip
├── environment.yml          # Entorno Conda (Python 3.11)
├── .python-version          # 3.11
├── src/flujos/              # Código instalable (src layout)
│   ├── bridge/              # Conexión PowerFactory
│   ├── studies/             # Estudios PF + siting Voronoi
│   ├── export/              # CSV / JSON / Excel / DataFrame
│   ├── decision_layer/      # Multicriterio (ML, CNN, GNN, evolutivos, generativos)
│   ├── geo/                 # KML / mapas
│   └── utils/               # Logging, helpers
└── tests/
    ├── unit/
    ├── integration/
    └── fixtures/
```

## Requisitos

- Windows, Linux o macOS; PowerFactory es únicamente un conector legado opcional
- Python **3.11–3.12** (64-bit), preferido **3.11**
- Entorno aislado del proyecto (`.venv` o conda `flujos`)

## Entorno de trabajo e instalación

| Archivo | Uso |
|---------|-----|
| `requirements.txt` | Dependencias runtime |
| `requirements-all.txt` | Runtime + GIS + ML + optimización + OpenDSS + acceso ODBC |
| `requirements-dev.txt` | Runtime + pytest / ruff / mypy |
| `requirements-ml.txt` | scikit-learn / torch (incluido por `requirements-all.txt`) |
| `environment.yml` | Entorno Conda `flujos` (Python 3.11) |
| `scripts/setup_env.ps1` | Crea `.venv` e instala requirements |
| `.python-version` | Marca 3.11 como versión del proyecto |

### Opción A — venv (recomendado)

```powershell
.\scripts\setup_env.ps1

.\.venv\Scripts\Activate.ps1
python scripts\detect_powerfactory.py
python scripts\run_all_studies.py
```

Antes de cada despliegue o corrida oficial, ejecute el gate local:

```powershell
flujos doctor
flujos doctor --live
```

El primer comando valida entorno, configuración, normativa, directorios e
instalación/bindings. `--live` abre PowerFactory en modo oculto, activa el
proyecto configurado y exige una red con barras y líneas. Ambos devuelven código
0 únicamente cuando todos los controles obligatorios pasan. Para automatización:

```powershell
flujos doctor --json
```

Runbook, criterios de liberación y recuperación: [`docs/production_runbook.md`](docs/production_runbook.md).

Los ejecutores de diagnóstico no crean comandos PowerFactory por defecto. Para
preparar deliberadamente un Study Case incompleto, use
`--allow-command-creation`.

### Validación con el modelo MV

Guarde y cierre primero cualquier ventana interactiva de PowerFactory. Luego:

```powershell
python scripts\run_pf_validation.py --extended
python scripts\capture_pf_golden.py --project "MV Distribution Network"
```

La captura queda `captured_unreviewed`. Solo un revisor técnico puede promoverla:

```powershell
python scripts\approve_pf_golden.py `
  --reviewer "Nombre del revisor" `
  --note "Revisión técnica del caso base" `
  --approve
```

Los costos reales se cargan desde
`templates/digsilent_data/investment_cost_catalog.csv`; el proxy interno de
optimización es adimensional y nunca se usa como CAPEX.

Manual equivalente:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-all.txt
pip install -r requirements-dev.txt
pip install -e ".[all,dev]"
copy .env.example .env
```

### Opción B — Conda

```powershell
conda env create -f environment.yml
conda activate flujos
```

### Dónde va cada código

| Carpeta | Contenido |
|---------|-----------|
| `src/flujos/bridge/` | Conexión, ActivateProject, orquestación de estudios |
| `src/flujos/studies/` | Un módulo por estudio (ComLdf, ComShc, ComRel, …) |
| `src/flujos/export/` | CSV / JSON / Excel consolidado por año/escenario |
| `src/flujos/decision_layer/` | ML, CNN, GNN, evolutivos, generativos, MCDM (sin MADRL) |
| `src/flujos/utils/` | Detección de PF, logging, validación vs caso base |
| `config/` | `settings.yaml` + `detected_paths.json` (auto) |
| `scripts/` | CLI batch: detect + run_all_studies |
| `outputs/` | Excel / CSV / JSON / logs generados |
| `data/reference/` | Casos base validados (golden) para comparación |

## Separación de responsabilidades

- **Bridge** (`bridge/`): conexión, activación de proyecto, ejecución de estudios.
- **Export** (`export/`): resultados estructurados indexados por año/escenario.
- **Decision layer** (`decision_layer/`): consume resultados exportados; no llama a la API de PowerFactory.
- **Sin MADRL** en esta línea: no HAPPO/MAAC/MASAC/MATD3 ni Gym/PettingZoo.

## Licencia

MIT (ajustar según necesidad del proyecto).
