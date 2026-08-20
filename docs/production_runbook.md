# Runbook de producción

## Gate de liberación

Una versión puede operar solamente si se cumplen todos estos puntos:

1. El árbol de trabajo corresponde a una versión identificable y revisada.
2. `ruff check src tests scripts` y `mypy src/flujos` terminan sin errores.
3. Las pruebas unitarias superan el umbral de cobertura configurado en CI.
4. `flujos doctor --live` termina con código 0.
5. Las diez pruebas de integración PowerFactory pasan con restauración estricta.
6. Existe respaldo del proyecto PowerFactory y un golden aprobado por un revisor técnico.

Comando de validación previo a una liberación:

```powershell
$env:FLUJOS_RUN_PF_INTEGRATION='1'
$env:FLUJOS_RUN_PF_EXTENDED='1'
flujos doctor --live
pytest tests/integration/test_powerfactory_live.py -q -m powerfactory
python scripts/run_pf_validation.py --extended
```

## Operación

- Cierre las sesiones interactivas antes de iniciar el modo engine.
- Ejecute una sola instancia por usuario/base de PowerFactory.
- No habilite creación automática de comandos salvo preparación controlada de un Study Case.
- Conserve JSON, Excel y logs de cada corrida junto con versión, escenario y fecha UTC.
- Trate `partial`, `failed` y `not_available` como resultados no aprobables; nunca como éxito.
- Reevalúe en PowerFactory toda propuesta antes de aprobar una inversión.

## Monitoreo mínimo

Registrar por corrida: código de salida, proyecto, Study Case, duración, estado por estudio,
número de registros/violaciones, restauración del estado y ruta de artefactos. Alertar ante:

- fallo de conexión/licencia;
- flujo de carga no convergente;
- restauración incompleta;
- estudio configurado ausente o parcial;
- salida vacía o caída abrupta de cobertura de datos;
- cambio no esperado de inventario de red.

## Recuperación

1. No reintente `GetApplication` dentro del mismo proceso: cierre el proceso Python.
2. Compruebe Licence Manager, sesiones abiertas y `flujos doctor`.
3. Restaure el proyecto desde el respaldo si el guard reporta restauración incompleta.
4. Repita primero las pruebas live básicas y después las extendidas.
5. Compare contra el golden aprobado. No promueva automáticamente una captura nueva.

Las trazas nativas de PowerFactory deben evaluarse junto al código de salida y los resultados.
Una traza con código 0 no reemplaza la revisión; una caída o restauración incompleta bloquea la
liberación.
