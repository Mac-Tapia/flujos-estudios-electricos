# Arquitectura física abierta y PINN/GNN

## Principios

- El modelo eléctrico neutral no depende de objetos propietarios.
- PowerFactory continúa siendo la referencia para aprobación.
- Pandapower actúa como solver abierto de reproducción y validación cruzada.
- Una PINN/GNN es exclusivamente un surrogate de screening.
- No se imputan resultados eléctricos faltantes.
- Toda comparación exige nombres de elementos comunes y tolerancias explícitas.

## Componentes

- `flujos.solvers.base`: modelo neutral, resultados y protocolo del solver.
- `flujos.solvers.pandapower_backend`: flujo AC abierto con importación opcional.
- `flujos.solvers.gridlabd_backend`: flujo GridLAB-D aislado por proceso.
- `flujos.solvers.powerfactory_adapter`: adapta el contrato ComLdf exportado.
- `flujos.solvers.validation`: gate de comparación entre solvers.
- `flujos.decision_layer.gnn.pinn`: objetivo supervisado más residuo AC de Kirchhoff.

## Instalación

```powershell
pip install -e ".[open-grid]"
```

## Política de decisión

Incluso cuando pandapower coincide con PowerFactory y la pérdida física de la
PINN/GNN es baja, `approval_allowed` permanece en `false`. El surrogate filtra y
prioriza; PowerFactory, el caso base aprobado y el revisor técnico autorizan.

## Siguiente ampliación de datos

El modelo neutral inicial incluye barras, líneas, cargas, generadores y slack.
Antes de reproducir toda la red MV deben añadirse transformadores, shunts,
acopladores, taps y sus conversiones con unidades verificadas. Un convertidor no
debe publicar cobertura completa mientras alguno de esos elementos permanezca
fuera del modelo abierto.

## Entrada DGS

DGS puede estar serializado como ASCII, XML, CSV, Excel u ODBC. El importador
debe seleccionarse después de inspeccionar el archivo real y declarar qué tablas
y clases fueron convertidas. No se considera válida una prueba DGS basada en un
fixture inventado. El backend GridLAB-D y la comparación con pandapower ya están
operativos; la conversión DGS real requiere que el archivo sea colocado dentro
del workspace o adjuntado al proyecto.
