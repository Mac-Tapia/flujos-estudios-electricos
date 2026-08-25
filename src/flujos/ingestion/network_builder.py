"""Construcción estricta del modelo neutral desde el contrato unificado."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any

import numpy as np

from flujos.ingestion.consolidator import ConsolidationError, load_unified_model
from flujos.solvers.base import (
    Bus,
    ExternalGrid,
    Generator,
    Line,
    Load,
    NetworkModel,
    Transformer,
)

ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("id", "fid", "name", "nombre", "element_id", "codigo"),
    "bus": ("bus", "bus_id", "node", "nodo", "terminal"),
    "nominal_kv": ("nominal_kv", "vn_kv", "uknom", "kv", "tension_kv", "voltaje_kv"),
    "from_bus": ("from_bus", "from", "bus_from", "nodo_origen", "desde"),
    "to_bus": ("to_bus", "to", "bus_to", "nodo_destino", "hasta"),
    "length_km": ("length_km", "longitud_km", "len_km", "length"),
    "r": ("r_ohm_per_km", "r_ohm_km", "r1", "resistance_ohm_km"),
    "x": ("x_ohm_per_km", "x_ohm_km", "x1", "reactance_ohm_km"),
    "c": ("c_nf_per_km", "c_nf_km", "c1"),
    "max_i": ("max_current_ka", "max_i_ka", "imax_ka", "ampacity_ka"),
    "p": ("p_mw", "mw", "active_power_mw", "potencia_mw"),
    "q": ("q_mvar", "mvar", "reactive_power_mvar", "reactivo_mvar"),
    "vm": ("vm_pu", "voltage_pu", "v_pu"),
    "angle": ("angle_deg", "va_degree", "angulo_deg"),
    "slack": ("is_slack", "slack", "external_grid", "swing"),
    "type": ("element_type", "tipo_elemento", "asset_type", "class", "tipo"),
    "in_service": ("in_service", "en_servicio", "status"),
    "hv_bus": ("hv_bus", "bus_hv", "nodo_at", "high_voltage_bus"),
    "lv_bus": ("lv_bus", "bus_lv", "nodo_bt", "low_voltage_bus"),
    "sn_mva": ("sn_mva", "rated_mva", "potencia_mva"),
    "vk_percent": ("vk_percent", "uk_percent", "impedance_percent"),
    "vkr_percent": ("vkr_percent", "ur_percent", "resistance_percent"),
}


def _lower(row: dict[str, Any]) -> dict[str, Any]:
    return {str(key).strip().lower(): value for key, value in row.items()}


def _get(row: dict[str, Any], field: str, default: Any = None) -> Any:
    normalized = _lower(row)
    for alias in ALIASES[field]:
        if alias in normalized and normalized[alias] is not None:
            return normalized[alias]
    return default


def _required(row: dict[str, Any], field: str, dataset: str) -> Any:
    value = _get(row, field)
    if value is None or str(value).strip() == "":
        raise ConsolidationError(f"{dataset}: falta campo {field} en {row}")
    return value


def _float(row: dict[str, Any], field: str, dataset: str, default: float | None = None) -> float:
    value = _get(row, field, default)
    if value is None:
        raise ConsolidationError(f"{dataset}: falta campo numérico {field}")
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise ConsolidationError(f"{dataset}: {field} no numérico: {value!r}") from exc


def _bool(row: dict[str, Any], field: str, default: bool = True) -> bool:
    value = _get(row, field, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {
        "0",
        "false",
        "no",
        "open",
        "abierto",
        "fuera_servicio",
    }


def _kind(name: str, rows: list[dict[str, Any]]) -> str | None:
    label = name.lower()
    if "elmterm" in label:
        return "bus"
    if "elmlne" in label and "elmlnesec" not in label:
        return "line"
    if "elmlod" in label:
        return "load"
    if "elmtr2" in label:
        return "transformer"
    if "elmxnet" in label:
        return "external_grid"
    if any(token in label for token in ("bus", "barr", "node", "nodo", "terminal")):
        return "bus"
    if any(token in label for token in ("line", "línea", "linea", "branch", "tramo")):
        return "line"
    if any(token in label for token in ("transformer", "transformador", "trafo")):
        return "transformer"
    if any(token in label for token in ("load", "carga", "demand")):
        return "load"
    if any(token in label for token in ("generator", "generador", "generation")):
        return "generator"
    if any(token in label for token in ("slack", "external_grid", "source", "fuente")):
        return "external_grid"
    if not rows:
        return None
    columns = set(_lower(rows[0]))
    if any(alias in columns for alias in ALIASES["from_bus"]) and any(
        alias in columns for alias in ALIASES["to_bus"]
    ):
        return "line"
    if any(alias in columns for alias in ALIASES["nominal_kv"]):
        return "bus"
    return None


def _typed_rows(
    datasets: dict[str, list[dict[str, Any]]],
) -> dict[str, list[tuple[str, dict[str, Any]]]]:
    result: dict[str, list[tuple[str, dict[str, Any]]]] = {
        kind: [] for kind in ("bus", "line", "transformer", "load", "generator", "external_grid")
    }
    for name, rows in datasets.items():
        default_kind = _kind(name, rows)
        for row in rows:
            explicit = str(_get(row, "type", "")).strip().lower()
            kind = default_kind
            if explicit in {"bus", "barra", "node", "nodo"}:
                kind = "bus"
            elif explicit in {"line", "linea", "línea", "branch"}:
                kind = "line"
            elif explicit in {"load", "carga", "demand"}:
                kind = "load"
            elif explicit in {"transformer", "transformador", "trafo"}:
                kind = "transformer"
            elif explicit in {"generator", "generador", "gen"}:
                kind = "generator"
            elif explicit in {"external_grid", "slack", "source", "fuente"}:
                kind = "external_grid"
            if kind:
                result[kind].append((name, row))
    return result


def _validate_connected(model: NetworkModel) -> None:
    graph: dict[str, set[str]] = {bus.id: set() for bus in model.buses}
    for line in model.lines:
        if line.in_service:
            graph[line.from_bus].add(line.to_bus)
            graph[line.to_bus].add(line.from_bus)
    for transformer in model.transformers:
        if transformer.in_service:
            graph[transformer.hv_bus].add(transformer.lv_bus)
            graph[transformer.lv_bus].add(transformer.hv_bus)
    visited = set()
    queue = deque(grid.bus for grid in model.external_grids)
    while queue:
        node = queue.popleft()
        if node in visited:
            continue
        visited.add(node)
        queue.extend(graph[node] - visited)
    missing = sorted(set(graph) - visited)
    if missing:
        raise ConsolidationError(f"Barras aisladas o sin conexión al slack: {missing}")


def build_network_model(source: str | Path | dict[str, Any]) -> NetworkModel:
    contract = load_unified_model(source) if not isinstance(source, dict) else source
    if not contract.get("ready_for_modules"):
        raise ConsolidationError("El contrato no está listo para módulos")
    datasets = contract.get("datasets", {})
    if any(name.upper().endswith("::SECTION") for name in datasets) and any(
        name.upper().endswith("::SOURCE") for name in datasets
    ):
        from flujos.ingestion.cyme_network_builder import build_cyme_network_model

        return build_cyme_network_model(contract)
    dgs_lines = next((rows for name, rows in datasets.items() if name.endswith("::ElmLne")), None)
    if dgs_lines is not None:
        from flujos import config
        from flujos.ingestion.dgs_network_builder import build_dgs_network_model
        from flujos.ingestion.dgs_type_resolver import complete_empty_dgs_line_types

        class_tables: dict[str, list[dict[str, Any]]] = {}
        for dataset_name, rows in datasets.items():
            class_name = dataset_name.rsplit("::", 1)[-1]
            class_tables.setdefault(class_name, []).extend(rows)
        settings = config.study_section("dgs_import")
        if settings.get("complete_empty_type_only", True):
            complete_empty_dgs_line_types(
                class_tables,
                defaults_by_voltage=settings.get("type_defaults_by_voltage") or {},
                unknown_voltage_default=settings.get("unknown_voltage_default"),
            )
        return build_dgs_network_model(
            class_tables, name=str(contract.get("system_id") or "DGS network")
        )
    typed = _typed_rows(contract.get("datasets", {}))
    buses = tuple(
        Bus(str(_required(row, "id", name)), _float(row, "nominal_kv", name))
        for name, row in typed["bus"]
    )
    lines = tuple(
        Line(
            str(_required(row, "id", name)),
            str(_required(row, "from_bus", name)),
            str(_required(row, "to_bus", name)),
            _float(row, "length_km", name),
            _float(row, "r", name),
            _float(row, "x", name),
            _float(row, "c", name, 0.0),
            _float(row, "max_i", name, 1.0),
            _bool(row, "in_service"),
        )
        for name, row in typed["line"]
    )
    transformers = tuple(
        Transformer(
            str(_required(row, "id", name)),
            str(_required(row, "hv_bus", name)),
            str(_required(row, "lv_bus", name)),
            _float(row, "sn_mva", name),
            _float(row, "vk_percent", name),
            _float(row, "vkr_percent", name),
            _bool(row, "in_service"),
        )
        for name, row in typed["transformer"]
    )
    loads = tuple(
        Load(
            str(_required(row, "id", name)),
            str(_required(row, "bus", name)),
            _float(row, "p", name),
            _float(row, "q", name, 0.0),
            _bool(row, "in_service"),
        )
        for name, row in typed["load"]
    )
    generators = tuple(
        Generator(
            str(_required(row, "id", name)),
            str(_required(row, "bus", name)),
            _float(row, "p", name),
            _float(row, "vm", name, 1.0),
            _bool(row, "in_service"),
        )
        for name, row in typed["generator"]
    )
    grids = [
        ExternalGrid(
            str(_required(row, "bus", name)),
            _float(row, "vm", name, 1.0),
            _float(row, "angle", name, 0.0),
        )
        for name, row in typed["external_grid"]
    ]
    for name, row in typed["bus"]:
        if _bool(row, "slack", False):
            grids.append(
                ExternalGrid(
                    str(_required(row, "id", name)),
                    _float(row, "vm", name, 1.0),
                    _float(row, "angle", name, 0.0),
                )
            )
    unique_grids = tuple({grid.bus: grid for grid in grids}.values())
    model = NetworkModel(
        name=str(contract["system_id"]),
        buses=buses,
        lines=lines,
        transformers=transformers,
        loads=loads,
        generators=generators,
        external_grids=unique_grids,
        metadata={
            "revision": str(contract["revision"]),
            "source_sha256": str(contract["content_sha256"]),
        },
    )
    model.validate()
    _validate_connected(model)
    return model


def network_to_pinn_inputs(model: NetworkModel, *, base_mva: float = 100.0) -> dict[str, Any]:
    """Construye Ybus e inyecciones en pu para PINN/GNN."""
    model.validate()
    if base_mva <= 0:
        raise ValueError("base_mva must be positive")
    order = {bus.id: index for index, bus in enumerate(model.buses)}
    # Una Ybus densa crece O(n²): 38 639 barras exigirían más de 22 GiB.
    # Para redes grandes conservamos las mismas admitancias en formato COO,
    # directamente utilizable por scipy/torch sparse. Los casos pequeños
    # mantienen el contrato denso histórico.
    dense = len(order) <= 5_000
    ybus = np.zeros((len(order), len(order)), dtype=complex) if dense else None
    sparse_values: dict[tuple[int, int], complex] = {}

    def add_admittance(i: int, j: int, value: complex) -> None:
        if ybus is not None:
            ybus[i, j] += value
        else:
            sparse_values[(i, j)] = sparse_values.get((i, j), 0j) + value
    for line in model.lines:
        if not line.in_service:
            continue
        voltage_kv = model.buses[order[line.from_bus]].nominal_kv
        zbase = voltage_kv**2 / base_mva
        impedance_pu = complex(line.r_ohm_per_km, line.x_ohm_per_km) * line.length_km / zbase
        if abs(impedance_pu) == 0:
            raise ConsolidationError(f"Impedancia cero en línea {line.id}")
        admittance = 1 / impedance_pu
        i, j = order[line.from_bus], order[line.to_bus]
        add_admittance(i, i, admittance)
        add_admittance(j, j, admittance)
        add_admittance(i, j, -admittance)
        add_admittance(j, i, -admittance)
    for transformer in model.transformers:
        if not transformer.in_service:
            continue
        resistance = transformer.vkr_percent / 100.0
        reactance = np.sqrt(max((transformer.vk_percent / 100.0) ** 2 - resistance**2, 0.0))
        impedance = complex(resistance, reactance) * base_mva / transformer.sn_mva
        if abs(impedance) == 0:
            raise ConsolidationError(f"Impedancia cero en transformador {transformer.id}")
        admittance = 1 / impedance
        i, j = order[transformer.hv_bus], order[transformer.lv_bus]
        add_admittance(i, i, admittance)
        add_admittance(j, j, admittance)
        add_admittance(i, j, -admittance)
        add_admittance(j, i, -admittance)
    p = np.zeros(len(order))
    q = np.zeros(len(order))
    for load in model.loads:
        if load.in_service:
            p[order[load.bus]] -= load.p_mw / base_mva
            q[order[load.bus]] -= load.q_mvar / base_mva
    for generator in model.generators:
        if generator.in_service:
            p[order[generator.bus]] += generator.p_mw / base_mva
    result = {
        "bus_order": list(order),
        "base_mva": base_mva,
        "p_inj": p.tolist(),
        "q_inj": q.tolist(),
        "slack_buses": [grid.bus for grid in model.external_grids],
    }
    if ybus is not None:
        result.update({"format": "dense", "g": ybus.real.tolist(), "b": ybus.imag.tolist()})
    else:
        entries = sorted(sparse_values.items())
        result.update({
            "format": "coo",
            "shape": [len(order), len(order)],
            "row": [index[0] for index, _ in entries],
            "col": [index[1] for index, _ in entries],
            "g_data": [value.real for _, value in entries],
            "b_data": [value.imag for _, value in entries],
        })
    return result
