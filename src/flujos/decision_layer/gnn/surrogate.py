"""Entrenamiento reproducible de un surrogate supervisado con contexto de grafo.

El modelo usa propagación determinista sobre la adyacencia de cada escenario y
un readout ridge multi-salida. Es deliberadamente pequeño y serializable: su
propósito es hacer screening, nunca sustituir la validación final con ComLdf.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from hashlib import sha256
from math import isfinite
from typing import Any, Mapping, Sequence

import numpy as np

SURROGATE_DATASET_SCHEMA = "flujos.gnn_surrogate_dataset/v1"
SURROGATE_MODEL_SCHEMA = "flujos.gnn_surrogate_model/v1"


@dataclass(frozen=True)
class SurrogateTrainingConfig:
    """Parámetros del gate, split y ajuste reproducible."""

    seed: int = 42
    test_fraction: float = 0.25
    min_samples: int = 20
    min_groups: int = 3
    min_train_samples: int = 10
    min_test_samples: int = 4
    ridge_alpha: float = 1e-6
    message_passing_steps: int = 2
    require_actual_source: bool = True

    def __post_init__(self) -> None:
        if not 0 < self.test_fraction < 1:
            raise ValueError("test_fraction debe estar entre 0 y 1")
        if min(self.min_samples, self.min_groups, self.min_train_samples, self.min_test_samples) < 1:
            raise ValueError("Los mínimos del gate deben ser positivos")
        if self.ridge_alpha < 0:
            raise ValueError("ridge_alpha no puede ser negativo")
        if self.message_passing_steps < 0:
            raise ValueError("message_passing_steps no puede ser negativo")


class DatasetGateError(ValueError):
    """Dataset rechazado antes del ajuste; conserva el reporte estructurado."""

    def __init__(self, report: Mapping[str, Any]):
        self.report = dict(report)
        reasons = "; ".join(str(item) for item in report.get("reasons", []))
        super().__init__(f"Dataset de surrogate rechazado: {reasons or 'causa no especificada'}")


def _names(payload: Mapping[str, Any], key: str) -> list[str]:
    raw = payload.get(key)
    if not isinstance(raw, list):
        return []
    return [str(value) for value in raw if isinstance(value, str) and value]


def _finite_mapping(value: Any, names: Sequence[str]) -> bool:
    if not isinstance(value, Mapping):
        return False
    return all(
        isinstance(value.get(name), (int, float)) and isfinite(float(value[name]))
        for name in names
    )


def _edge_pair(edge: Any) -> tuple[str, str] | None:
    if isinstance(edge, Mapping):
        source, target = edge.get("source"), edge.get("target")
    elif isinstance(edge, (list, tuple)) and len(edge) >= 2:
        source, target = edge[0], edge[1]
    else:
        return None
    if source is None or target is None:
        return None
    return str(source), str(target)


def _source_is_actual(dataset: Mapping[str, Any]) -> bool:
    source = dataset.get("source")
    if not isinstance(source, Mapping):
        return False
    kind = str(source.get("kind", "")).lower()
    solver = str(source.get("solver", "")).lower().replace(" ", "")
    return kind == "powerfactory" and solver in {
        "comldf",
        "powerfactory.comldf",
        "digsilentpowerfactory.comldf",
    }


def validate_surrogate_dataset(
    dataset: Mapping[str, Any],
    config: SurrogateTrainingConfig | None = None,
) -> dict[str, Any]:
    """Valida procedencia, cobertura de grafo y suficiencia estadística.

    Las filas incompletas se cuentan pero no se imputan. Un escenario solo es
    utilizable cuando todas sus barras tienen features completas para poder
    ejecutar la propagación de mensajes; dentro de él pueden faltar targets y
    esas filas simplemente quedan fuera del ajuste.
    """
    cfg = config or SurrogateTrainingConfig()
    reasons: list[str] = []
    warnings: list[str] = []
    if dataset.get("schema_version") != SURROGATE_DATASET_SCHEMA:
        reasons.append("schema_version_no_soportada")

    feature_names = _names(dataset, "feature_names")
    target_names = _names(dataset, "target_names")
    if not feature_names or len(feature_names) != len(set(feature_names)):
        reasons.append("feature_names_ausentes_o_duplicados")
    if not target_names or len(target_names) != len(set(target_names)):
        reasons.append("target_names_ausentes_o_duplicados")
    if cfg.require_actual_source and not _source_is_actual(dataset):
        reasons.append("source_no_es_powerfactory_comldf")

    raw_samples = dataset.get("samples")
    samples = list(raw_samples) if isinstance(raw_samples, list) else []
    if not samples:
        reasons.append("samples_ausentes")
    raw_graphs = dataset.get("graphs")
    graphs = raw_graphs if isinstance(raw_graphs, Mapping) else {}
    if not graphs:
        reasons.append("graphs_ausentes")

    duplicate_ids: set[str] = set()
    seen_ids: set[str] = set()
    duplicate_keys: set[tuple[str, str]] = set()
    seen_keys: set[tuple[str, str]] = set()
    by_group: dict[str, dict[str, dict[str, Any]]] = {}
    feature_complete = 0
    target_complete = 0
    for index, raw in enumerate(samples):
        if not isinstance(raw, Mapping):
            continue
        sample = dict(raw)
        sample_id = str(sample.get("sample_id") or f"row:{index}")
        if sample_id in seen_ids:
            duplicate_ids.add(sample_id)
        seen_ids.add(sample_id)
        scenario = str(sample.get("scenario") or "")
        node_id = str(sample.get("node_id") or "")
        if not scenario or not node_id:
            continue
        key = (scenario, node_id)
        if key in seen_keys:
            duplicate_keys.add(key)
        seen_keys.add(key)
        by_group.setdefault(scenario, {})[node_id] = sample
        if _finite_mapping(sample.get("features"), feature_names):
            feature_complete += 1
        if _finite_mapping(sample.get("targets"), target_names):
            target_complete += 1

    if duplicate_ids:
        reasons.append("sample_id_duplicado")
    if duplicate_keys:
        reasons.append("scenario_node_duplicado")

    scenario_reports = dataset.get("scenario_reports")
    reports = scenario_reports if isinstance(scenario_reports, Mapping) else {}
    valid_groups: list[str] = []
    invalid_groups: dict[str, list[str]] = {}
    valid_sample_ids: list[str] = []
    valid_rows: list[dict[str, Any]] = []
    for scenario, node_samples in sorted(by_group.items()):
        problems: list[str] = []
        graph = graphs.get(scenario)
        if not isinstance(graph, Mapping):
            invalid_groups[scenario] = ["graph_missing"]
            continue
        raw_nodes = graph.get("node_ids")
        node_ids = [str(node) for node in raw_nodes] if isinstance(raw_nodes, list) else []
        if not node_ids or len(node_ids) != len(set(node_ids)):
            problems.append("graph_node_ids_missing_or_duplicated")
        parsed_edges = [_edge_pair(edge) for edge in list(graph.get("edges") or [])]
        if any(edge is None for edge in parsed_edges):
            problems.append("graph_edge_malformed")
        node_set = set(node_ids)
        if any(edge and (edge[0] not in node_set or edge[1] not in node_set) for edge in parsed_edges):
            problems.append("graph_edge_references_unknown_node")
        missing_features = [
            node
            for node in node_ids
            if node not in node_samples
            or not _finite_mapping(node_samples[node].get("features"), feature_names)
        ]
        if missing_features:
            problems.append(f"features_missing_for_{len(missing_features)}_graph_nodes")

        if cfg.require_actual_source:
            report = reports.get(scenario)
            if not isinstance(report, Mapping):
                problems.append("scenario_report_missing")
            elif str(report.get("load_flow_status")) not in {"success", "partial"}:
                problems.append("load_flow_not_success_or_partial")

        if problems:
            invalid_groups[scenario] = problems
            continue
        valid_groups.append(scenario)
        for node_id in node_ids:
            sample = node_samples[node_id]
            if _finite_mapping(sample.get("targets"), target_names):
                valid_rows.append(sample)
                valid_sample_ids.append(str(sample.get("sample_id")))

    if len(valid_groups) < cfg.min_groups:
        reasons.append(f"insufficient_groups:{len(valid_groups)}<{cfg.min_groups}")
    if len(valid_rows) < cfg.min_samples:
        reasons.append(f"insufficient_samples:{len(valid_rows)}<{cfg.min_samples}")

    if valid_rows and target_names:
        y = np.asarray(
            [[float(row["targets"][target]) for target in target_names] for row in valid_rows],
            dtype=float,
        )
        constant_targets = [
            target_names[index]
            for index in range(len(target_names))
            if float(np.ptp(y[:, index])) <= 1e-12
        ]
        if constant_targets:
            reasons.append("constant_targets:" + ",".join(constant_targets))

    if target_complete < len(samples):
        warnings.append(f"{len(samples) - target_complete} filas con targets incompletos")
    if feature_complete < len(samples):
        warnings.append(f"{len(samples) - feature_complete} filas con features incompletas")
    if invalid_groups:
        warnings.append(f"{len(invalid_groups)} escenarios excluidos por cobertura")

    report = {
        "accepted": not reasons,
        "status": "accepted" if not reasons else "rejected",
        "reasons": reasons,
        "warnings": warnings,
        "schema_version": dataset.get("schema_version"),
        "source_is_actual_powerfactory": _source_is_actual(dataset),
        "feature_names": feature_names,
        "target_names": target_names,
        "samples_total": len(samples),
        "samples_feature_complete": feature_complete,
        "samples_target_complete": target_complete,
        "samples_usable": len(valid_rows),
        "groups_total": len(by_group),
        "groups_usable": valid_groups,
        "invalid_groups": invalid_groups,
        "valid_sample_ids": valid_sample_ids,
    }
    return report


def _normalized_adjacency(node_ids: Sequence[str], edges: Sequence[Any]) -> np.ndarray:
    count = len(node_ids)
    adjacency = np.eye(count, dtype=float)
    index = {node_id: position for position, node_id in enumerate(node_ids)}
    for raw in edges:
        pair = _edge_pair(raw)
        if pair is None or pair[0] not in index or pair[1] not in index:
            continue
        i, j = index[pair[0]], index[pair[1]]
        if i != j:
            adjacency[i, j] = 1.0
            adjacency[j, i] = 1.0
    degree = adjacency.sum(axis=1)
    degree[degree == 0] = 1.0
    inverse_sqrt = np.diag(1.0 / np.sqrt(degree))
    return inverse_sqrt @ adjacency @ inverse_sqrt


def _propagated_features(
    dataset: Mapping[str, Any],
    *,
    feature_names: Sequence[str],
    groups: Sequence[str],
    steps: int,
) -> dict[tuple[str, str], np.ndarray]:
    samples = [row for row in list(dataset.get("samples") or []) if isinstance(row, Mapping)]
    by_key = {(str(row.get("scenario")), str(row.get("node_id"))): row for row in samples}
    graphs = dataset.get("graphs")
    assert isinstance(graphs, Mapping)
    output: dict[tuple[str, str], np.ndarray] = {}
    for scenario in groups:
        graph = graphs[scenario]
        assert isinstance(graph, Mapping)
        node_ids = [str(node) for node in graph["node_ids"]]
        x = np.asarray(
            [
                [float(by_key[(scenario, node)]["features"][name]) for name in feature_names]
                for node in node_ids
            ],
            dtype=float,
        )
        adjacency = _normalized_adjacency(node_ids, list(graph.get("edges") or []))
        h = x
        for _ in range(steps):
            h = adjacency @ h
        for index, node_id in enumerate(node_ids):
            output[(scenario, node_id)] = h[index]
    return output


def _dataset_digest(dataset: Mapping[str, Any]) -> str:
    payload = json.dumps(dataset, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(payload.encode("utf-8")).hexdigest()


def _metrics(y_true: np.ndarray, y_pred: np.ndarray, targets: Sequence[str]) -> dict[str, Any]:
    per_target: dict[str, Any] = {}
    for index, target in enumerate(targets):
        error = y_pred[:, index] - y_true[:, index]
        mae = float(np.mean(np.abs(error)))
        rmse = float(np.sqrt(np.mean(error**2)))
        denominator = float(np.sum((y_true[:, index] - np.mean(y_true[:, index])) ** 2))
        target_range = float(np.ptp(y_true[:, index]))
        r2 = None if denominator <= 1e-12 else float(1.0 - np.sum(error**2) / denominator)
        per_target[target] = {
            "mae": mae,
            "rmse": rmse,
            "r2": r2,
            "normalized_rmse_by_test_range": None
            if target_range <= 1e-12
            else rmse / target_range,
        }
    normalized = [
        item["normalized_rmse_by_test_range"]
        for item in per_target.values()
        if item["normalized_rmse_by_test_range"] is not None
    ]
    return {
        "per_target": per_target,
        "aggregate_mean_normalized_rmse": float(np.mean(normalized)) if normalized else None,
        "aggregate_note": "MAE/RMSE retain target units; only normalized RMSE is aggregated.",
    }


def train_surrogate(
    dataset: Mapping[str, Any],
    config: SurrogateTrainingConfig | None = None,
) -> dict[str, Any]:
    """Valida, divide por escenario y entrena el surrogate.

    El split es por escenario, no por barra, para evitar que barras del mismo
    flujo de potencia aparezcan simultáneamente en train y test.
    """
    cfg = config or SurrogateTrainingConfig()
    gate = validate_surrogate_dataset(dataset, cfg)
    if not gate["accepted"]:
        raise DatasetGateError(gate)

    groups = sorted(str(group) for group in gate["groups_usable"])
    rng = np.random.default_rng(cfg.seed)
    shuffled = [groups[index] for index in rng.permutation(len(groups))]
    test_group_count = max(1, int(round(len(groups) * cfg.test_fraction)))
    test_group_count = min(test_group_count, len(groups) - 1)
    test_groups = sorted(shuffled[:test_group_count])
    train_groups = sorted(shuffled[test_group_count:])

    feature_names = list(gate["feature_names"])
    target_names = list(gate["target_names"])
    propagated = _propagated_features(
        dataset,
        feature_names=feature_names,
        groups=groups,
        steps=cfg.message_passing_steps,
    )
    raw_samples = [row for row in list(dataset.get("samples") or []) if isinstance(row, Mapping)]
    allowed_ids = set(gate["valid_sample_ids"])
    rows = [row for row in raw_samples if str(row.get("sample_id")) in allowed_ids]
    rows.sort(key=lambda row: (str(row.get("scenario")), str(row.get("node_id"))))

    x = np.asarray(
        [propagated[(str(row["scenario"]), str(row["node_id"]))] for row in rows],
        dtype=float,
    )
    y = np.asarray(
        [[float(row["targets"][target]) for target in target_names] for row in rows],
        dtype=float,
    )
    train_mask = np.asarray([str(row["scenario"]) in train_groups for row in rows], dtype=bool)
    test_mask = np.asarray([str(row["scenario"]) in test_groups for row in rows], dtype=bool)
    train_count = int(np.sum(train_mask))
    test_count = int(np.sum(test_mask))
    split_reasons: list[str] = []
    if train_count < cfg.min_train_samples:
        split_reasons.append(f"insufficient_train_samples:{train_count}<{cfg.min_train_samples}")
    if test_count < cfg.min_test_samples:
        split_reasons.append(f"insufficient_test_samples:{test_count}<{cfg.min_test_samples}")
    if train_count:
        train_feature_scale = np.std(x[train_mask], axis=0)
        if bool(np.all(train_feature_scale <= 1e-12)):
            split_reasons.append("insufficient_feature_variation_in_train")
        constant_train_targets = [
            target_names[index]
            for index in range(len(target_names))
            if float(np.ptp(y[train_mask, index])) <= 1e-12
        ]
        if constant_train_targets:
            split_reasons.append("constant_train_targets:" + ",".join(constant_train_targets))
    if split_reasons:
        split_report = {**gate, "accepted": False, "status": "rejected", "reasons": split_reasons}
        raise DatasetGateError(split_report)

    x_train, y_train = x[train_mask], y[train_mask]
    mean = np.mean(x_train, axis=0)
    scale = np.std(x_train, axis=0)
    constant_features = [
        feature_names[index] for index, value in enumerate(scale) if float(value) <= 1e-12
    ]
    scale = np.where(scale <= 1e-12, 1.0, scale)
    x_train_scaled = (x_train - mean) / scale
    y_mean = np.mean(y_train, axis=0)
    y_centered = y_train - y_mean
    identity = np.eye(x_train_scaled.shape[1], dtype=float)
    lhs = x_train_scaled.T @ x_train_scaled + cfg.ridge_alpha * identity
    rhs = x_train_scaled.T @ y_centered
    try:
        coefficients = np.linalg.solve(lhs, rhs)
    except np.linalg.LinAlgError:
        coefficients = np.linalg.pinv(lhs) @ rhs

    x_test_scaled = (x[test_mask] - mean) / scale
    prediction = x_test_scaled @ coefficients + y_mean
    metrics = _metrics(y[test_mask], prediction, target_names)
    train_sample_ids = [str(row["sample_id"]) for row, selected in zip(rows, train_mask) if selected]
    test_sample_ids = [str(row["sample_id"]) for row, selected in zip(rows, test_mask) if selected]
    return {
        "schema_version": SURROGATE_MODEL_SCHEMA,
        "status": "trained",
        "model_kind": "graph_message_passing_ridge",
        "decision_scope": "screening_only_requires_powerfactory_revalidation",
        "dataset_sha256": _dataset_digest(dataset),
        "feature_names": feature_names,
        "target_names": target_names,
        "training_config": asdict(cfg),
        "gate": {key: value for key, value in gate.items() if key != "valid_sample_ids"},
        "split": {
            "strategy": "group_holdout_by_scenario",
            "seed": cfg.seed,
            "train_groups": train_groups,
            "test_groups": test_groups,
            "train_sample_ids": train_sample_ids,
            "test_sample_ids": test_sample_ids,
        },
        "preprocessing": {
            "message_passing_steps": cfg.message_passing_steps,
            "adjacency": "symmetric_normalized_with_self_loops",
            "mean": mean.tolist(),
            "scale": scale.tolist(),
            "constant_features": constant_features,
        },
        "parameters": {
            "coefficients": coefficients.tolist(),
            "intercept": y_mean.tolist(),
        },
        "metrics": metrics,
    }


def predict_surrogate(model: Mapping[str, Any], dataset: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Predice targets para todos los nodos con features completas del dataset."""
    if model.get("schema_version") != SURROGATE_MODEL_SCHEMA or model.get("status") != "trained":
        raise ValueError("Modelo de surrogate no entrenado o schema no soportado")
    if dataset.get("schema_version") != SURROGATE_DATASET_SCHEMA:
        raise ValueError("Dataset de inferencia con schema no soportado")
    feature_names = [str(name) for name in model.get("feature_names") or []]
    target_names = [str(name) for name in model.get("target_names") or []]
    if _names(dataset, "feature_names") != feature_names:
        raise ValueError("feature_names del dataset no coinciden con el modelo")

    raw_samples = [row for row in list(dataset.get("samples") or []) if isinstance(row, Mapping)]
    complete = [row for row in raw_samples if _finite_mapping(row.get("features"), feature_names)]
    groups = sorted({str(row.get("scenario")) for row in complete})
    propagated = _propagated_features(
        dataset,
        feature_names=feature_names,
        groups=groups,
        steps=int((model.get("preprocessing") or {}).get("message_passing_steps", 0)),
    )
    mean = np.asarray((model.get("preprocessing") or {})["mean"], dtype=float)
    scale = np.asarray((model.get("preprocessing") or {})["scale"], dtype=float)
    coefficients = np.asarray((model.get("parameters") or {})["coefficients"], dtype=float)
    intercept = np.asarray((model.get("parameters") or {})["intercept"], dtype=float)
    output: list[dict[str, Any]] = []
    for row in complete:
        key = (str(row.get("scenario")), str(row.get("node_id")))
        if key not in propagated:
            continue
        prediction = ((propagated[key] - mean) / scale) @ coefficients + intercept
        output.append(
            {
                "sample_id": str(row.get("sample_id")),
                "scenario": key[0],
                "node_id": key[1],
                "predictions": {
                    target: float(prediction[index]) for index, target in enumerate(target_names)
                },
            }
        )
    return output


__all__ = [
    "DatasetGateError",
    "SURROGATE_DATASET_SCHEMA",
    "SURROGATE_MODEL_SCHEMA",
    "SurrogateTrainingConfig",
    "predict_surrogate",
    "train_surrogate",
    "validate_surrogate_dataset",
]
