# Architecture overview

See root `README.md` for the repository layout.
Thesis title & research contributions: [`docs/research.md`](../research.md).
Bibliography for the decision layer: [`docs/bibliography.md`](../bibliography.md).

## Layers

1. **Bridge** — PowerFactory COM/API (connection, ActivateProject, Execute studies).
2. **Studies** — one module per study type.
3. **Export** — structured results by year/scenario → Excel / CSV / JSON.
4. **Decision layer** — multiobjective/multicriteria consumers of exported data only.
   Canonical pipeline: **cribado → NSGA-II planes → TOPSIS/VIKOR** (`pipeline_mode=nsga2_topsis`).
   Weighting: equal / explicit / **CRITIC** / entropy / **AHP**.
   Actionable proposals: `solution_proposals` (refuerzo / paralelo / TR / soporte tensión).
   Bibliography: [`docs/bibliography.md`](../bibliography.md).
