"""Captura de muestras reales ComLdf para el surrogate de grafos."""

from __future__ import annotations

from math import isfinite
from typing import TYPE_CHECKING, Any, Sequence

from flujos.contracts import runtime_metadata
from flujos.decision_layer.gnn.surrogate import SURROGATE_DATASET_SCHEMA
from flujos.decision_layer.gnn.topology import extract_topology_from_bridge, read_quantity

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge, ScenarioInfo


FEATURE_NAMES = [
    "nominal_voltage_kv",
    "node_degree",
    "closed_neighborhood_nominal_voltage_mean_kv",
    "system_load_mw",
    "system_load_mvar",
]
TARGET_NAMES = ["voltage_pu", "angle_deg"]


def _finite_number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and isfinite(float(value)):
        return float(value)
    return None


def _graph_structure(topology: dict[str, Any]) -> tuple[list[str], list[list[str]], dict[str, set[str]]]:
    node_ids = [str(node["id"]) for node in topology.get("nodes") or []]
    neighbors: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    edges: list[list[str]] = []
    for raw in topology.get("edges") or []:
        if not isinstance(raw, dict):
            continue
        source, target = str(raw.get("source")), str(raw.get("target"))
        if source not in neighbors or target not in neighbors:
            continue
        edges.append([source, target])
        if source != target:
            neighbors[source].add(target)
            neighbors[target].add(source)
    return node_ids, edges, neighbors


def _demand_values(result: dict[str, Any]) -> tuple[float | None, float | None]:
    summary = result.get("summary")
    demand = summary.get("demand") if isinstance(summary, dict) else None
    if not isinstance(demand, dict):
        return None, None
    return _finite_number(demand.get("p_total_mw")), _finite_number(demand.get("q_total_mvar"))


def capture_powerfactory_surrogate_dataset(
    bridge: PowerFactoryBridge,
    scenarios: Sequence[ScenarioInfo],
    *,
    project_name: str,
    system_base_mva: float | None = None,
) -> dict[str, Any]:
    """Ejecuta ComLdf por escenario y captura features/targets con procedencia.

    Solo se leen resultados después de un ``success``/``partial`` real. Si el
    flujo falla no se reutilizan valores que pudieran haber quedado de una
    ejecución anterior. El Study Case original se restaura al finalizar.
    """
    samples: list[dict[str, Any]] = []
    graphs: dict[str, Any] = {}
    scenario_reports: dict[str, Any] = {}
    bridge.remember_original_case()
    try:
        for scenario in scenarios:
            bridge.activate_scenario(scenario)
            result = bridge.run_study("load_flow")
            status = str(result.get("status") or "failed")
            trustworthy_result = status in {"success", "partial"}
            topology = extract_topology_from_bridge(
                bridge,
                system_base_mva=system_base_mva,
                include_out_of_service=False,
            )
            node_ids, edges, neighbors = _graph_structure(topology)
            graphs[scenario.key] = {
                "node_ids": node_ids,
                "edges": edges,
                "topology_status": topology.get("status"),
                "coverage": topology.get("coverage"),
                "attributes": topology.get("attributes"),
                "units": topology.get("units"),
                "per_unit": topology.get("per_unit"),
                "warnings": topology.get("warnings"),
                "omissions": topology.get("omissions"),
                "parameter_issues": topology.get("parameter_issues"),
            }

            demand_p, demand_q = _demand_values(result) if trustworthy_result else (None, None)
            buses = list(getattr(bridge.cache, "buses", None) or [])
            nodes = list(topology.get("nodes") or [])
            nominal_by_id: dict[str, float | None] = {}
            for node in nodes:
                observation = (node.get("attributes") or {}).get("nominal_voltage")
                nominal_by_id[str(node["id"])] = (
                    _finite_number(observation.get("value"))
                    if isinstance(observation, dict)
                    else None
                )

            for index, node in enumerate(nodes):
                node_id = str(node["id"])
                bus = buses[index] if index < len(buses) else None
                nominal_observation = (node.get("attributes") or {}).get("nominal_voltage")
                nominal_kv = nominal_by_id.get(node_id)
                neighbor_nominals = [nominal_kv] + [
                    nominal_by_id.get(neighbor) for neighbor in sorted(neighbors.get(node_id, set()))
                ]
                valid_neighbor_nominals = [
                    value for value in neighbor_nominals if isinstance(value, (int, float))
                ]
                neighbor_mean = (
                    float(sum(valid_neighbor_nominals) / len(valid_neighbor_nominals))
                    if valid_neighbor_nominals
                    and len(valid_neighbor_nominals) == len(neighbor_nominals)
                    else None
                )
                raw_features: dict[str, float | None] = {
                    "nominal_voltage_kv": nominal_kv,
                    "node_degree": float(len(neighbors.get(node_id, set()))),
                    "closed_neighborhood_nominal_voltage_mean_kv": neighbor_mean,
                    "system_load_mw": demand_p,
                    "system_load_mvar": demand_q,
                }
                features = {
                    name: float(value)
                    for name, value in raw_features.items()
                    if isinstance(value, (int, float)) and isfinite(float(value))
                }
                voltage = (
                    read_quantity(bus, ("m:u",), target_unit="pu")
                    if trustworthy_result and bus is not None
                    else None
                )
                angle = (
                    read_quantity(bus, ("m:phiu",), target_unit="degree")
                    if trustworthy_result and bus is not None
                    else None
                )
                targets: dict[str, float] = {}
                if voltage is not None:
                    targets["voltage_pu"] = float(voltage["value"])
                if angle is not None:
                    targets["angle_deg"] = float(angle["value"])
                missing_features = [name for name in FEATURE_NAMES if name not in features]
                missing_targets = [name for name in TARGET_NAMES if name not in targets]
                samples.append(
                    {
                        "sample_id": f"{scenario.key}::{node_id}",
                        "scenario": scenario.key,
                        "node_id": node_id,
                        "features": features,
                        "targets": targets,
                        "feature_status": "complete" if not missing_features else "partial",
                        "target_status": "complete" if not missing_targets else "partial",
                        "missing_features": missing_features,
                        "missing_targets": missing_targets,
                        "source_result_status": status,
                        "feature_provenance": {
                            "nominal_voltage_kv": nominal_observation,
                            "node_degree": {
                                "value": len(neighbors.get(node_id, set())),
                                "unit": "dimensionless",
                                "derivation": "count of in-service ElmLne neighbors",
                            },
                            "closed_neighborhood_nominal_voltage_mean_kv": {
                                "value": neighbor_mean,
                                "unit": "kv",
                                "source_nodes": [node_id]
                                + sorted(neighbors.get(node_id, set())),
                            },
                            "system_load_mw": {
                                "value": demand_p,
                                "unit": "mw",
                                "source": "load_flow.summary.demand.p_total_mw",
                            },
                            "system_load_mvar": {
                                "value": demand_q,
                                "unit": "mvar",
                                "source": "load_flow.summary.demand.q_total_mvar",
                            },
                        },
                        "target_provenance": {
                            "voltage_pu": voltage,
                            "angle_deg": angle,
                        },
                    }
                )

            complete_features = sum(
                1
                for sample in samples
                if sample["scenario"] == scenario.key and sample["feature_status"] == "complete"
            )
            complete_targets = sum(
                1
                for sample in samples
                if sample["scenario"] == scenario.key and sample["target_status"] == "complete"
            )
            scenario_reports[scenario.key] = {
                "load_flow_status": status,
                "load_flow_message": result.get("message"),
                "nodes_total": len(nodes),
                "samples_feature_complete": complete_features,
                "samples_target_complete": complete_targets,
                "topology_status": topology.get("status"),
                "topology_coverage": topology.get("coverage"),
            }
    finally:
        bridge.restore_original_case()

    feature_complete = sum(sample["feature_status"] == "complete" for sample in samples)
    target_complete = sum(sample["target_status"] == "complete" for sample in samples)
    scenarios_successful = sum(
        report.get("load_flow_status") in {"success", "partial"}
        for report in scenario_reports.values()
    )
    complete = bool(samples) and feature_complete == len(samples) and target_complete == len(samples)
    complete = complete and scenarios_successful == len(scenario_reports)
    complete = complete and all(
        graph.get("topology_status") == "complete" for graph in graphs.values()
    )
    return {
        "schema_version": SURROGATE_DATASET_SCHEMA,
        "status": "complete" if complete else "partial",
        "source": {
            "kind": "powerfactory",
            "solver": "PowerFactory.ComLdf",
            "project": project_name,
            "capture_policy": "read results only after success/partial; no imputation",
        },
        "metadata": runtime_metadata(),
        "feature_names": list(FEATURE_NAMES),
        "target_names": list(TARGET_NAMES),
        "feature_contract": {
            "nominal_voltage_kv": {"unit": "kV", "source": "ElmTerm.uknom"},
            "node_degree": {"unit": "dimensionless", "source": "in-service ElmLne endpoints"},
            "closed_neighborhood_nominal_voltage_mean_kv": {
                "unit": "kV",
                "source": "mean of verified ElmTerm.uknom over self plus in-service neighbors",
            },
            "system_load_mw": {
                "unit": "MW",
                "source": "load_flow.summary.demand.p_total_mw",
            },
            "system_load_mvar": {
                "unit": "Mvar",
                "source": "load_flow.summary.demand.q_total_mvar",
            },
        },
        "target_contract": {
            "voltage_pu": {"unit": "pu", "source": "ElmTerm.m:u"},
            "angle_deg": {"unit": "degree", "source": "ElmTerm.m:phiu"},
        },
        "graphs": graphs,
        "scenario_reports": scenario_reports,
        "samples": samples,
        "coverage": {
            "scenarios_total": len(scenario_reports),
            "scenarios_with_load_flow_result": scenarios_successful,
            "samples_total": len(samples),
            "samples_feature_complete": feature_complete,
            "samples_target_complete": target_complete,
        },
        "limitations": [
            "La conectividad usa ElmLne en servicio; acopladores/switches no están codificados.",
            "El modelo entrenado es solo para screening y exige reevaluación con ComLdf.",
            "No se imputan tensiones, ángulos, demanda, topología ni unidades ausentes.",
        ],
    }


__all__ = [
    "FEATURE_NAMES",
    "TARGET_NAMES",
    "capture_powerfactory_surrogate_dataset",
]
