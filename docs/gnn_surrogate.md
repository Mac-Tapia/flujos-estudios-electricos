# Surrogate de grafos para PowerFactory

El bloque GNN sirve para *screening* rápido. PowerFactory `ComLdf` continúa
siendo la fuente de verdad y toda propuesta seleccionada debe reevaluarse allí.
El modelo no reemplaza el flujo AC ni constituye aprobación técnica.

## Estado implementado

- `extract_topology_from_bridge` exporta barras, conexiones e impedancias con
  procedencia por atributo, unidad reportada, cobertura y estado
  `complete`/`partial`.
- Ningún nombre de atributo implica una unidad. El valor solo se usa cuando
  `GetAttributeUnit` confirma una unidad soportada.
- `c:R1/c:X1` se conserva en ohmios si PowerFactory informa ohmios. La
  conversión a pu requiere `--system-base-mva` explícito y tensiones nominales
  iguales y verificadas en ambos terminales.
- Una línea con terminales válidos permanece en el grafo aunque falten R/X;
  la parametrización eléctrica queda `partial`, sin rellenar valores.
- El dataset supervisado conserva features, targets, atributos/unidades fuente,
  estado de cada corrida y filas incompletas. Estas últimas se reportan y no se
  imputan.
- El entrenamiento hace propagación de mensajes sobre la adyacencia normalizada
  y ajusta un readout ridge multi-salida. El split es por Study Case para evitar
  fuga entre barras de una misma solución ComLdf.

La API oficial distingue el elemento de línea `ElmLne` y su tipo asignado
([DIgSILENT: modelado de líneas](https://www.digsilent.de/en/faq-reader-powerfactory/how-do-you-model-overhead-lines-and-cables-in-powerfactory.html)).
Por eso el extractor registra si R/X provienen del elemento calculado o de
`TypLne.rline/xline × ElmLne.dline`, en vez de mezclar ambas fuentes.

## Gate de datos

Por defecto el entrenamiento exige:

1. schema `flujos.gnn_surrogate_dataset/v1`;
2. procedencia `powerfactory` y solver `PowerFactory.ComLdf`;
3. al menos 20 targets completos distribuidos en 3 escenarios;
4. features completas para todos los nodos del grafo de cada escenario usado;
5. targets no constantes;
6. mínimos separados para train y test.

Un incumplimiento produce `DatasetGateError` con razones estructuradas y no
genera un modelo. La semilla, grupos del split, IDs de muestra, checksum del
dataset, escalado, coeficientes y métricas MAE/RMSE/R² quedan en el artefacto.

## Captura y entrenamiento sobre `MV Distribution Network`

Guarde y cierre primero cualquier ventana de PowerFactory: una instancia GUI
abierta puede impedir que `GetApplicationExt('Lenovo Legion')` inicie el modo
engine. Después ejecute desde un proceso Python nuevo:

```powershell
python scripts/capture_train_gnn_surrogate.py `
  --project "MV Distribution Network" `
  --user "Lenovo Legion"
```

Para revisar primero el dataset sin entrenar:

```powershell
python scripts/capture_train_gnn_surrogate.py --capture-only
```

Para entrenar nuevamente un dataset ya capturado, sin abrir PowerFactory:

```powershell
python scripts/capture_train_gnn_surrogate.py `
  --dataset data/reference/mv_distribution_network_gnn_dataset.json
```

No pase `--system-base-mva` hasta confirmar la base aprobada del modelo. Sin esa
opción las impedancias físicas se conservan honestamente en ohmios y el reporte
pu queda `not_requested`.

Artefactos esperados:

- `data/reference/mv_distribution_network_gnn_dataset.json`;
- `outputs/json/mv_distribution_network_gnn_surrogate.json`.

## Limitaciones visibles

- El grafo operativo incluye líneas `ElmLne` en servicio; acopladores y estados
  detallados de switches aún no forman parte de sus aristas.
- Las features globales de demanda provienen del snapshot exportado por el
  bridge; si P/Q no están disponibles, el escenario es rechazado.
- Barras sin `m:u` o `m:phiu` se conservan como filas parciales, nunca como cero.
- Un buen error de test offline no prueba cumplimiento normativo ni desempeño
  fuera de los escenarios capturados.
