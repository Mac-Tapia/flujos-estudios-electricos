"""Preselección geográfica auditable para planeamiento con modelos abiertos."""

from __future__ import annotations

from typing import Any, Iterable


def _point(feature: dict[str, Any]) -> list[float] | None:
    geometry = feature.get("geometry") or {}
    coordinates = geometry.get("coordinates")
    if geometry.get("type") == "Point" and isinstance(coordinates, list):
        return coordinates[:2]
    if geometry.get("type") == "LineString" and isinstance(coordinates, list) and coordinates:
        middle = coordinates[len(coordinates) // 2]
        return middle[:2] if isinstance(middle, list) else None
    return None


def build_open_planning_screening(
    preview: dict[str, Any], result: dict[str, Any], studies: Iterable[str]
) -> dict[str, Any]:
    selected = set(studies)
    features = preview.get("features") or []
    bus_features = {
        str((item.get("properties") or {}).get("id") or item.get("id")): item
        for item in features
        if (item.get("geometry") or {}).get("type") == "Point"
    }
    pandapower = (result.get("solvers") or {}).get("pandapower") or {}
    voltages = {
        str(item.get("bus_id")): float(item["voltage_pu"])
        for item in pandapower.get("buses") or []
        if item.get("voltage_pu") is not None
    }
    output: dict[str, Any] = {
        "schema": "flujos.open-planning-screening/v1",
        "scope": "preselección; requiere validación eléctrica y datos de equipo antes de inversión",
        "studies": {},
    }
    if "voltage_regulator_siting" in selected:
        candidates = []
        for bus, voltage in sorted(voltages.items(), key=lambda item: item[1])[:20]:
            feature = bus_features.get(bus)
            candidates.append({"bus": bus, "voltage_pu": voltage, "coordinates": _point(feature) if feature else None, "priority": "high" if voltage < 0.95 else "review"})
        output["studies"]["voltage_regulator_siting"] = {
            "status": "screening",
            "candidates": candidates,
            "missing_for_final": ["serie temporal", "modelo de regulador", "límites de operaciones de tap"],
        }
    if "recloser_siting" in selected:
        branches = [item for item in features if (item.get("properties") or {}).get("element_type") in {"line", "cable"} and (item.get("properties") or {}).get("network_role") != "tie"]
        branches.sort(key=lambda item: (bool((item.get("properties") or {}).get("terminal_branch")), float((item.get("properties") or {}).get("electrical_depth") or 0)), reverse=True)
        output["studies"]["recloser_siting"] = {
            "status": "screening",
            "candidates": [{"element": (item.get("properties") or {}).get("id") or item.get("id"), "from_bus": (item.get("properties") or {}).get("from_bus"), "to_bus": (item.get("properties") or {}).get("to_bus"), "coordinates": _point(item), "feeder_id": (item.get("properties") or {}).get("feeder_id")} for item in branches[:20]],
            "missing_for_final": ["corrientes de falla", "curvas de coordinación", "tasas de falla λ/MTTR", "costos"],
        }
    if "load_transfer" in selected:
        ties = [item for item in features if (item.get("properties") or {}).get("network_role") == "tie"]
        output["studies"]["load_transfer"] = {
            "status": "screening",
            "candidates": [{"tie": (item.get("properties") or {}).get("id") or item.get("id"), "from_bus": (item.get("properties") or {}).get("from_bus"), "to_bus": (item.get("properties") or {}).get("to_bus"), "from_feeder": (item.get("properties") or {}).get("from_feeder_id"), "to_feeder": (item.get("properties") or {}).get("to_feeder_id"), "coordinates": _point(item)} for item in ties],
            "missing_for_final": ["ampacidades verificadas", "barrido N-1", "maniobras de seccionamiento", "protecciones"],
        }
    return output
