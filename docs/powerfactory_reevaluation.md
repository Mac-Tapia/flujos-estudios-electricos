# Cierre de reevaluación PowerFactory

`scripts/reevaluate_plan.py` compara dos exportaciones JSON ya calculadas, por
escenario y estudio obligatorio. No abre PowerFactory, no materializa variantes
y no modifica el modelo.

Ejemplo:

```powershell
python scripts/reevaluate_plan.py base.json alternativa.json `
  --studies load_flow short_circuit reliability stability `
  --output outputs/json/reevaluation_mv.json
```

Estados posibles:

- `incomplete`: falta cobertura, calidad, estado exitoso, identidad normativa o
  trazabilidad PowerFactory.
- `regression`: apareció al menos una regresión técnica.
- `no_improvement`: la evidencia comparable no demuestra mejoras.
- `eligible_for_technical_review`: hay mejora sin regresiones, pero solo habilita
  una revisión técnica humana.

La salida siempre fija `automatic_final_approval: false`. El indicador
`powerfactory_reevaluated` solo es verdadero cuando ambos datasets son distintos,
trazables al mismo proyecto PowerFactory, usan la misma normativa y cubren todos
los escenarios/estudios solicitados con datos completos.
