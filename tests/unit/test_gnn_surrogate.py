"""Pruebas sintéticas del gate y entrenamiento; no requieren PowerFactory."""

from __future__ import annotations

from copy import deepcopy

import numpy as np
import pytest

from flujos.decision_layer.gnn import (
    DatasetGateError,
    SurrogateTrainingConfig,
    capture_powerfactory_surrogate_dataset,
    predict_surrogate,
    train_surrogate,
    validate_surrogate_dataset,
)
from flujos.decision_layer.gnn.surrogate import SURROGATE_DATASET_SCHEMA

FEATURES = ["nominal_kv", "degree", "system_p_mw"]
TARGETS = ["voltage_pu", "angle_deg"]


def _normalized_ring(size: int) -> np.ndarray:
    adjacency = np.eye(size)
    for index in range(size):
        adjacency[index, (index + 1) % size] = 1.0
        adjacency[(index + 1) % size, index] = 1.0
    degree = adjacency.sum(axis=1)
    inverse = np.diag(1.0 / np.sqrt(degree))
    return inverse @ adjacency @ inverse


def _dataset(*, groups: int = 5, nodes: int = 8) -> dict:
    node_ids = [f"B{index}" for index in range(nodes)]
    edges = [[node_ids[index], node_ids[(index + 1) % nodes]] for index in range(nodes)]
    adjacency = _normalized_ring(nodes)
    samples = []
    graphs = {}
    reports = {}
    for group_index in range(groups):
        scenario = f"S{group_index}"
        graphs[scenario] = {"node_ids": node_ids, "edges": edges}
        reports[scenario] = {"load_flow_status": "success"}
        x = np.asarray(
            [
                [
                    10.0 + 0.25 * node_index,
                    2.0,
                    20.0 + 3.0 * group_index + 0.1 * node_index,
                ]
                for node_index in range(nodes)
            ]
        )
        h = adjacency @ adjacency @ x
        for node_index, node_id in enumerate(node_ids):
            voltage = 0.92 + h[node_index] @ np.array([0.002, 0.001, 0.0005])
            angle = -5.0 + h[node_index] @ np.array([0.03, -0.01, 0.02])
            samples.append(
                {
                    "sample_id": f"{scenario}::{node_id}",
                    "scenario": scenario,
                    "node_id": node_id,
                    "features": dict(zip(FEATURES, x[node_index])),
                    "targets": {"voltage_pu": voltage, "angle_deg": angle},
                }
            )
    return {
        "schema_version": SURROGATE_DATASET_SCHEMA,
        "source": {"kind": "synthetic", "solver": "closed_form_test"},
        "feature_names": FEATURES,
        "target_names": TARGETS,
        "graphs": graphs,
        "scenario_reports": reports,
        "samples": samples,
    }


def _config(**overrides) -> SurrogateTrainingConfig:
    values = {
        "seed": 17,
        "test_fraction": 0.25,
        "min_samples": 20,
        "min_groups": 3,
        "min_train_samples": 16,
        "min_test_samples": 4,
        "ridge_alpha": 1e-8,
        "message_passing_steps": 2,
        "require_actual_source": False,
    }
    values.update(overrides)
    return SurrogateTrainingConfig(**values)


def test_dataset_gate_accepts_complete_graph_groups_without_imputation():
    report = validate_surrogate_dataset(_dataset(), _config())
    assert report["accepted"] is True
    assert report["samples_total"] == 40
    assert report["samples_usable"] == 40
    assert report["groups_usable"] == ["S0", "S1", "S2", "S3", "S4"]


def test_training_is_reproducible_and_split_is_by_scenario():
    dataset = _dataset()
    first = train_surrogate(dataset, _config())
    second = train_surrogate(dataset, _config())

    assert first["parameters"] == second["parameters"]
    assert first["split"] == second["split"]
    assert first["metrics"] == second["metrics"]
    assert set(first["split"]["train_groups"]).isdisjoint(first["split"]["test_groups"])
    assert first["metrics"]["per_target"]["voltage_pu"]["rmse"] < 1e-5
    assert first["metrics"]["per_target"]["angle_deg"]["rmse"] < 1e-5
    assert first["decision_scope"] == "screening_only_requires_powerfactory_revalidation"


def test_predict_surrogate_returns_all_graph_nodes():
    dataset = _dataset()
    model = train_surrogate(dataset, _config())
    predictions = predict_surrogate(model, dataset)
    assert len(predictions) == 40
    assert set(predictions[0]["predictions"]) == set(TARGETS)


def test_gate_rejects_dataset_with_too_few_real_targets():
    dataset = _dataset(groups=2, nodes=4)
    report = validate_surrogate_dataset(dataset, _config())
    assert report["accepted"] is False
    assert any(reason.startswith("insufficient_groups") for reason in report["reasons"])
    assert any(reason.startswith("insufficient_samples") for reason in report["reasons"])
    with pytest.raises(DatasetGateError):
        train_surrogate(dataset, _config())


def test_gate_requires_explicit_powerfactory_comldf_provenance_by_default():
    report = validate_surrogate_dataset(_dataset(), SurrogateTrainingConfig())
    assert report["accepted"] is False
    assert "source_no_es_powerfactory_comldf" in report["reasons"]


def test_training_rejects_features_without_any_train_variation():
    dataset = _dataset()
    for sample in dataset["samples"]:
        sample["features"] = {name: 1.0 for name in FEATURES}
    with pytest.raises(DatasetGateError) as captured:
        train_surrogate(dataset, _config())
    assert "insufficient_feature_variation_in_train" in captured.value.report["reasons"]


def test_missing_feature_excludes_whole_graph_group_instead_of_filling_zero():
    dataset = deepcopy(_dataset())
    dataset["samples"][0]["features"].pop("system_p_mw")
    report = validate_surrogate_dataset(dataset, _config())
    assert "S0" in report["invalid_groups"]
    assert report["samples_usable"] == 32
    assert any("features_missing_for_1_graph_nodes" in item for item in report["invalid_groups"]["S0"])


class _PfObject:
    def __init__(self, name, *, units=None, **attributes):
        self.loc_name = name
        self._units = units or {}
        self.__dict__.update(attributes)

    def GetAttribute(self, name):
        if name in self.__dict__:
            return self.__dict__[name]
        raise AttributeError(name)

    def GetAttributeUnit(self, name):
        return self._units.get(name, "")

    def GetAttributeDescription(self, name, short=0):
        return name

    def GetFullName(self):
        return self.loc_name


class _PfCache:
    def __init__(self, buses, lines):
        self.buses = buses
        self.lines = lines


class _Scenario:
    key = "BASE/2026"


class _CaptureBridge:
    def __init__(self):
        bus1 = _PfObject(
            "B1",
            units={"uknom": "kV", "m:u": "p.u.", "m:phiu": "deg"},
            uknom=10.0,
            **{"m:u": 1.01, "m:phiu": 0.0},
        )
        bus2 = _PfObject(
            "B2",
            units={"uknom": "kV", "m:u": "p.u.", "m:phiu": "deg"},
            uknom=10.0,
            **{"m:u": 0.98, "m:phiu": -1.2},
        )
        line = _PfObject(
            "L1",
            units={"c:R1": "Ohm", "c:X1": "Ohm"},
            bus1=bus1,
            bus2=bus2,
            **{"c:R1": 0.1, "c:X1": 0.2},
        )
        self.cache = _PfCache([bus1, bus2], [line])
        self.restored = False

    def remember_original_case(self):
        pass

    def activate_scenario(self, scenario):
        self.active = scenario.key

    def restore_original_case(self):
        self.restored = True

    def run_study(self, study):
        assert study == "load_flow"
        return {
            "status": "success",
            "message": "ComLdf OK",
            "summary": {"demand": {"p_total_mw": 5.0, "q_total_mvar": 1.5}},
        }


def test_capture_exports_real_values_units_and_restores_original_case():
    bridge = _CaptureBridge()
    dataset = capture_powerfactory_surrogate_dataset(
        bridge,
        [_Scenario()],
        project_name="MV Distribution Network",
    )
    assert bridge.restored is True
    assert dataset["source"]["solver"] == "PowerFactory.ComLdf"
    assert dataset["status"] == "complete"
    assert dataset["samples"][0]["targets"] == {"voltage_pu": 1.01, "angle_deg": 0.0}
    assert dataset["samples"][1]["features"]["system_load_mw"] == 5.0
    assert dataset["samples"][0]["feature_provenance"]["nominal_voltage_kv"][
        "reported_unit"
    ] == "kV"
    assert dataset["graphs"]["BASE/2026"]["attributes"]["resistance"][
        "reported_units_observed"
    ] == ["Ohm"]
    assert dataset["scenario_reports"]["BASE/2026"]["load_flow_status"] == "success"
