"""Agentes de grafos (GNN) — topología barras/líneas o grafo de criterios.

Torch opcional; fallback propagación de mensajes NumPy.

Literatura de referencia (physics-informed GNN para OPF / contingencias):
docs/bibliography.md #49-56 (PINCO/Varbella et al. 2024; López-García &
Domínguez-Navarro 2024; Pham & Li 2024; Ngo et al. 2024; Nakiganda &
Chatzivasileiadis 2023; Saur 2024).

## Nota de diseño clave: DigSILENT PowerFactory YA es el medio físico

El "physics-informed" de la literatura reemplaza un solver AC-OPF costoso
por una red entrenada con una pérdida de residuo físico (Kirchhoff). En
este proyecto NO corresponde reemplazar el solver: DigSILENT PowerFactory
(`ComLdf`, vía `PowerFactoryBridge`) YA resuelve las ecuaciones de flujo de
potencia exactamente sobre el modelo real (líneas, transformadores, taps,
límites) — es la fuente de verdad física, no una aproximación a mejorar.

El rol correcto de un GNN aquí es el de **surrogate rápido y verificable**
para las exploraciones masivas donde llamar a PowerFactory repetidamente es
el cuello de botella (NSGA-II con miles de evaluaciones —
`evolutionary.run_plan_search`—, o screening N-k de contingencias —
`studies.reliability_compositions`—): entrenar contra resultados reales
exportados de PowerFactory, con una pérdida física (`physics_loss`) que
penaliza estados inconsistentes con Kirchhoff, y validar/recalibrar
periódicamente contra `bridge.run_study("load_flow")` real. Patrón
"surrogate-assisted NSGA-II": Yagoubi & Bederina 2023, docs/bibliography.md
#59.

Esta versión implementa el componente físico (`power_flow_residual`,
`physics_loss`, `ybus_from_lines`), extracción de topología auditable y una
ruta de entrenamiento supervisado reproducible. La extracción registra
atributo y unidad de cada cantidad y declara cobertura `complete`/`partial`;
el entrenamiento rechaza datasets insuficientes en vez de imputarlos. El hook
para capturar muestras ComLdf reales está en
`scripts/capture_train_gnn_surrogate.py`; ver `docs/gnn_surrogate.md`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from flujos.decision_layer.gnn.capture import capture_powerfactory_surrogate_dataset
from flujos.decision_layer.gnn.surrogate import (
    DatasetGateError,
    SurrogateTrainingConfig,
    predict_surrogate,
    train_surrogate,
    validate_surrogate_dataset,
)
from flujos.decision_layer.gnn.topology import extract_topology_from_bridge


@dataclass
class NetworkGraph:
    """Grafo simple: nodos con features y aristas no dirigidas."""

    node_ids: list[str]
    features: np.ndarray  # (N, F)
    edges: list[tuple[int, int]] = field(default_factory=list)
    adjacency: np.ndarray | None = None

    def __post_init__(self) -> None:
        n = len(self.node_ids)
        if self.adjacency is None:
            adj = np.eye(n, dtype=float)
            for i, j in self.edges:
                if 0 <= i < n and 0 <= j < n:
                    adj[i, j] = 1.0
                    adj[j, i] = 1.0
            # Normalización simétrica
            deg = adj.sum(axis=1)
            deg[deg == 0] = 1.0
            d_inv = np.diag(1.0 / np.sqrt(deg))
            self.adjacency = d_inv @ adj @ d_inv


# ---------------------------------------------------------- Physics (AC power flow)


def power_flow_residual(
    v: np.ndarray,
    theta: np.ndarray,
    p_inj: np.ndarray,
    q_inj: np.ndarray,
    g: np.ndarray,
    b: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Residuo de las ecuaciones de flujo de potencia AC en forma polar — la
    "physics loss" que hace physics-informed a un GNN/surrogate:

        P_i_calc = V_i * sum_k V_k * (G_ik*cos(th_i-th_k) + B_ik*sin(th_i-th_k))
        Q_i_calc = V_i * sum_k V_k * (G_ik*sin(th_i-th_k) - B_ik*cos(th_i-th_k))
        residuo  = inyección especificada - inyección calculada

    Ecuación estándar de flujo de potencia AC (Kundur, docs/bibliography.md
    #44) — la misma que resuelve internamente ComLdf en PowerFactory vía
    Newton-Raphson. En un estado físicamente consistente (solución real de
    flujo de potencia) el residuo es cero.

    Validación de precisión (tests/unit/test_gnn_physics.py): se contrasta
    contra la formulación equivalente en fasores complejos S = V·conj(Y·V)
    — dos caminos de cálculo matemáticamente independientes que deben
    coincidir si la implementación es correcta.

    Parámetros (todos arrays de forma (n_bus,) salvo g, b que son (n_bus,n_bus)):
        v, theta: magnitud (pu) y ángulo (rad) de tensión por barra.
        p_inj, q_inj: inyección neta de P/Q por barra (generación - carga, pu).
        g, b: conductancia/susceptancia de la matriz de admitancia de barra.
    """
    dtheta = theta[:, None] - theta[None, :]
    vv = v[:, None] * v[None, :]
    p_calc = np.sum(vv * (g * np.cos(dtheta) + b * np.sin(dtheta)), axis=1)
    q_calc = np.sum(vv * (g * np.sin(dtheta) - b * np.cos(dtheta)), axis=1)
    return p_inj - p_calc, q_inj - q_calc


def physics_loss(
    v: np.ndarray,
    theta: np.ndarray,
    p_inj: np.ndarray,
    q_inj: np.ndarray,
    g: np.ndarray,
    b: np.ndarray,
) -> float:
    """Norma L2 del residuo P/Q — cero exactamente en un estado físicamente
    consistente. Término de pérdida física para entrenar un surrogate GNN
    contra datos reales de PowerFactory (ver nota de diseño del módulo)."""
    dp, dq = power_flow_residual(v, theta, p_inj, q_inj, g, b)
    return float(np.sum(dp**2) + np.sum(dq**2))


def ybus_from_lines(n_bus: int, lines: list[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray]:
    """
    Construye G+jB (matriz de admitancia de barra) desde un modelo de línea
    serie simple: `lines` = [{"from": i, "to": j, "r_pu": r, "x_pu": x}, ...].

    Y_serie = 1/(r+jx) = r/(r²+x²) - j·x/(r²+x²); se suma en la diagonal
    (i,i) y (j,j), se resta en (i,j) y (j,i) — construcción estándar de
    matriz de admitancia de barra (Grainger & Stevenson / Bergen & Vittal;
    la misma física que Kundur #44).

    Nota de precisión (aproximación deliberada, documentada): este modelo
    omite la admitancia shunt de línea (capacitancia distribuida, B/2 en
    cada extremo) y no modela transformadores (relación de transformación,
    desfase). PowerFactory sí los incluye. Para usar esto como ground truth
    de entrenamiento de un surrogate fiel habría que extender el builder con
    esos términos — no se agregan aquí para no reportar una precisión mayor
    a la que esta función realmente tiene.
    """
    g = np.zeros((n_bus, n_bus), dtype=float)
    b = np.zeros((n_bus, n_bus), dtype=float)
    for ln in lines:
        if "r_pu" not in ln or "x_pu" not in ln:
            continue
        try:
            i, j = int(ln["from"]), int(ln["to"])
            r, x = float(ln["r_pu"]), float(ln["x_pu"])
        except (KeyError, TypeError, ValueError):
            continue
        if not np.isfinite(r) or not np.isfinite(x):
            continue
        z2 = r * r + x * x
        if z2 < 1e-12 or i == j or not (0 <= i < n_bus and 0 <= j < n_bus):
            continue
        gs, bs = r / z2, -x / z2
        g[i, i] += gs
        g[j, j] += gs
        g[i, j] -= gs
        g[j, i] -= gs
        b[i, i] += bs
        b[j, j] += bs
        b[i, j] -= bs
        b[j, i] -= bs
    return g, b


def build_network_graph(topology: dict[str, Any] | None = None, **kwargs: Any) -> NetworkGraph:
    """
    Construye grafo desde topología exportada {nodes, edges} o desde costos de criterios.

    Si no hay topología, usa nodos = criterios y aristas densas (grafo completo).
    """
    scenario_scores: dict[str, dict[str, float]] | None = kwargs.get("scenario_scores")
    criteria: list[str] | None = kwargs.get("criteria")

    if topology and topology.get("nodes"):
        nodes = [
            str(n.get("id")) if isinstance(n, dict) and n.get("id") is not None else str(n)
            for n in topology["nodes"]
        ]
        feat_list = []
        for n in topology["nodes"]:
            if isinstance(n, dict):
                nominal = (n.get("attributes") or {}).get("nominal_voltage")
                raw_feature = n.get("feature", n.get("value"))
                if not isinstance(raw_feature, (int, float)) and isinstance(nominal, dict):
                    raw_feature = nominal.get("value")
                if isinstance(raw_feature, (int, float)):
                    feat_list.append([float(raw_feature), 1.0])
                else:
                    # El segundo canal es una máscara explícita: 0.0 no se
                    # interpreta como una medición real cuando el dato falta.
                    feat_list.append([0.0, 0.0])
            else:
                feat_list.append([0.0, 0.0])
        features = np.asarray(feat_list, dtype=float)
        if features.ndim == 1:
            features = features.reshape(-1, 1)
        edges: list[tuple[int, int]] = []
        id_to_idx = {nid: i for i, nid in enumerate(nodes)}
        raw_edges = list(topology.get("edges") or [])
        if not raw_edges:
            raw_edges = list(topology.get("lines") or [])
        for e in raw_edges:
            if isinstance(e, (list, tuple)) and len(e) >= 2:
                a, b = str(e[0]), str(e[1])
                if a in id_to_idx and b in id_to_idx:
                    edges.append((id_to_idx[a], id_to_idx[b]))
            elif isinstance(e, dict):
                source, target = e.get("source"), e.get("target")
                if source is None and isinstance(e.get("from"), int):
                    source = nodes[int(e["from"])]
                if target is None and isinstance(e.get("to"), int):
                    target = nodes[int(e["to"])]
                a, b = str(source), str(target)
                if a in id_to_idx and b in id_to_idx:
                    edges.append((id_to_idx[a], id_to_idx[b]))
        return NetworkGraph(node_ids=nodes, features=features, edges=edges)

    # Fallback: grafo de criterios
    if scenario_scores:
        crit = criteria or sorted({c for row in scenario_scores.values() for c in row})
        # Feature = costo medio observado + cobertura. Las claves ausentes no
        # se completan con 0.0; el canal de cobertura hace visible la ausencia.
        feats = []
        for c in crit:
            vals = [
                float(row[c])
                for row in scenario_scores.values()
                if c in row and isinstance(row[c], (int, float)) and np.isfinite(float(row[c]))
            ]
            coverage = len(vals) / len(scenario_scores) if scenario_scores else 0.0
            feats.append([float(np.mean(vals)) if vals else 0.0, coverage])
        features = np.asarray(feats, dtype=float)
        edges = [(i, j) for i in range(len(crit)) for j in range(i + 1, len(crit))]
        return NetworkGraph(node_ids=list(crit), features=features, edges=edges)

    return NetworkGraph(node_ids=["empty"], features=np.zeros((1, 1)), edges=[])


def _numpy_message_passing(graph: NetworkGraph, steps: int = 2) -> np.ndarray:
    h = np.asarray(graph.features, dtype=float)
    adj = graph.adjacency
    assert adj is not None
    for _ in range(steps):
        h = np.tanh(adj @ h)
    return h


def _torch_message_passing(graph: NetworkGraph, steps: int = 2) -> np.ndarray:
    import torch
    import torch.nn as nn

    h = torch.tensor(graph.features, dtype=torch.float32)
    adj = torch.tensor(graph.adjacency, dtype=torch.float32)
    lin = nn.Linear(h.shape[1], h.shape[1], bias=False)
    with torch.no_grad():
        # No hay pesos entrenados en este agente legacy. Una matriz aleatoria
        # haría variar el ranking entre ejecuciones; identidad reproduce la
        # propagación NumPy de forma determinista y no finge aprendizaje.
        lin.weight.copy_(torch.eye(h.shape[1], dtype=torch.float32))
        for _ in range(steps):
            h = torch.tanh(adj @ lin(h))
    return h.numpy()


def _scenario_score_from_embedding(
    costs: dict[str, float],
    node_ids: list[str],
    embeddings: np.ndarray,
) -> float:
    """Combina embedding de nodos con costos del escenario → utilidad."""
    if embeddings.size == 0:
        return 0.0
    emb_norm = np.linalg.norm(embeddings, axis=1)
    emb_norm = emb_norm / (emb_norm.sum() or 1.0)
    matched = [(index, float(costs[node])) for index, node in enumerate(node_ids) if node in costs]
    # Si los nodos son criterios, ponderar solo observaciones presentes. Si
    # representan barras, usar la media de criterios realmente disponibles.
    # Nunca se completa una clave ausente con costo cero.
    if matched:
        indices = np.asarray([index for index, _ in matched], dtype=int)
        weights = emb_norm[indices]
        weights = weights / (weights.sum() or 1.0)
        cost = float(np.dot(weights, np.asarray([value for _, value in matched], dtype=float)))
    else:
        observed = np.asarray([float(value) for value in costs.values()], dtype=float)
        cost = float(observed.mean()) if observed.size else 0.0
    return float(1.0 / (1.0 + cost))


def _evaluate_physics_state(physics_state: dict[str, Any], *, tol: float = 1e-3) -> dict[str, Any]:
    """
    Chequeo de consistencia física de un estado (V, theta, P, Q) candidato
    — p.ej. producido por un surrogate GNN antes de aceptarlo como válido,
    o para diagnosticar qué tan lejos está de una solución real de flujo de
    potencia (comparable contra un resultado real de `bridge.run_study`
    "load_flow"). No reemplaza a PowerFactory: es una verificación barata
    de que un estado candidato no viola Kirchhoff antes de gastar una
    llamada real a ComLdf.

    `physics_state` requiere: v, theta, p_inj, q_inj (arrays); y g, b
    (matrices) o bien lines + n_bus (para construir Y vía `ybus_from_lines`).
    """
    v = np.asarray(physics_state["v"], dtype=float)
    theta = np.asarray(physics_state["theta"], dtype=float)
    p_inj = np.asarray(physics_state["p_inj"], dtype=float)
    q_inj = np.asarray(physics_state["q_inj"], dtype=float)

    if "g" in physics_state and "b" in physics_state:
        g = np.asarray(physics_state["g"], dtype=float)
        b = np.asarray(physics_state["b"], dtype=float)
    else:
        g, b = ybus_from_lines(len(v), physics_state.get("lines") or [])

    dp, dq = power_flow_residual(v, theta, p_inj, q_inj, g, b)
    loss = float(np.sum(dp**2) + np.sum(dq**2))
    max_dp = float(np.max(np.abs(dp))) if dp.size else 0.0
    max_dq = float(np.max(np.abs(dq))) if dq.size else 0.0
    return {
        "physics_loss": loss,
        "max_p_mismatch_pu": max_dp,
        "max_q_mismatch_pu": max_dq,
        "consistent": bool(max_dp < tol and max_dq < tol),
        "tol": tol,
    }


def run_gnn_agent(
    graph: Any = None,
    *,
    scenario_scores: dict[str, dict[str, float]] | None = None,
    topology: dict[str, Any] | None = None,
    criteria: list[str] | None = None,
    steps: int = 2,
    physics_state: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Propaga mensajes sobre el grafo y puntúa cada escenario.

    `physics_state`: opcional — si se provee (V, theta, P, Q + admitancia o
    líneas), se agrega `physics_consistency` al resultado con el chequeo de
    Kirchhoff (ver `_evaluate_physics_state`)."""
    if graph is None:
        graph = build_network_graph(
            topology,
            scenario_scores=scenario_scores,
            criteria=criteria,
        )
    if not isinstance(graph, NetworkGraph):
        raise TypeError("graph debe ser NetworkGraph o None")

    backend = "numpy"
    try:
        import torch  # noqa: F401

        embeddings = _torch_message_passing(graph, steps=steps)
        backend = "torch"
    except ImportError:
        embeddings = _numpy_message_passing(graph, steps=steps)

    physics_consistency = (
        _evaluate_physics_state(physics_state) if physics_state is not None else None
    )

    if scenario_scores is None:
        score = float(1.0 / (1.0 + np.abs(embeddings).mean()))
        out = {
            "backend": backend,
            "utilities": {"graph": score},
            "ranking": ["graph"],
            "node_ids": graph.node_ids,
        }
        if physics_consistency is not None:
            out["physics_consistency"] = physics_consistency
        return out

    utilities = {
        s: _scenario_score_from_embedding(costs, graph.node_ids, embeddings)
        for s, costs in scenario_scores.items()
    }
    ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)
    out = {
        "backend": backend,
        "utilities": utilities,
        "ranking": ranking,
        "node_ids": graph.node_ids,
    }
    if physics_consistency is not None:
        out["physics_consistency"] = physics_consistency
    return out


__all__ = [
    "NetworkGraph",
    "build_network_graph",
    "run_gnn_agent",
    "power_flow_residual",
    "physics_loss",
    "ybus_from_lines",
    "extract_topology_from_bridge",
    "capture_powerfactory_surrogate_dataset",
    "DatasetGateError",
    "SurrogateTrainingConfig",
    "train_surrogate",
    "validate_surrogate_dataset",
    "predict_surrogate",
]
