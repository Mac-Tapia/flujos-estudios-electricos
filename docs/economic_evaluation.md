# Evaluación económica de candidatos PIDE/PIT

La evaluación monetaria está separada del cribado técnico. El campo histórico
`investment_proxy` sigue disponible para que NSGA-II y el generador comparen
alternativas, pero es **adimensional**: no es CAPEX, presupuesto, tarifa ni moneda.

La puerta de inversión usa exclusivamente datos declarados en
`templates/digsilent_data/investment_cost_catalog.csv`. No se imputan costos ni el
valor de energía no suministrada (ENS). Cada registro se enlaza por
`(element, action)` y debe indicar las fuentes de costos y beneficios.

Para un horizonte `n` y tasa decimal `r`, con flujos al final de cada año:

```text
factor_anualidad = n                                      si r = 0
factor_anualidad = (1 - (1 + r)^(-n)) / r                si r != 0
beneficio_ENS_anual = ENS_evitada_MWh/año × valor_por_MWh
PV_costos = CAPEX + OPEX_anual × factor_anualidad
PV_beneficios = beneficio_anual_total × factor_anualidad
VAN = PV_beneficios - PV_costos
```

El estado `complete` exige importes, moneda, año base, horizonte, tasa y fuentes.
Un VAN calculable con una fuente ausente permanece `incomplete`. Una pareja ENS
parcial también bloquea el gate; no se supone que el componente ausente sea cero.

API principal:

```python
from flujos.decision_layer.economics import (
    evaluate_economics,
    load_economic_catalog,
    merge_economic_catalog,
)

catalog = load_economic_catalog("templates/digsilent_data/investment_cost_catalog.csv")
candidates = merge_economic_catalog(candidates, catalog)
evaluation = evaluate_economics(candidates[0]["economic_inputs"])
```

El ejecutor offline acepta el mismo catálogo y conserva su checksum en la
proveniencia de salida:

```text
python scripts/run_decision_layer.py --input outputs/json/studies.json \
  --economic-catalog templates/digsilent_data/investment_cost_catalog.csv
```

La suma automática de un portafolio está deshabilitada: antes de agregar VAN deben
homologarse moneda, año base y criterios financieros de todas las acciones.
