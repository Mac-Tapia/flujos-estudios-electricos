"""Extracción auditable de topología desde el bridge de PowerFactory.

La API de PowerFactory expone tanto atributos calculados como parámetros de
tipo. Este módulo nunca deduce la unidad a partir del nombre del atributo:
``GetAttributeUnit`` debe confirmar la unidad antes de usar un valor. De ese
modo una resistencia en ohmios no termina etiquetada silenciosamente como pu.
"""

from __future__ import annotations

from math import isfinite
from typing import Any, Iterable

from flujos.studies._helpers import object_name, pf_attr


def _full_name(obj: Any) -> str:
    getter = getattr(obj, "GetFullName", None)
    if callable(getter):
        try:
            value = getter()
            if value:
                return str(value)
        except Exception:
            pass
    return object_name(obj)


def _reported_unit(obj: Any, attribute: str) -> str | None:
    getter = getattr(obj, "GetAttributeUnit", None)
    if not callable(getter):
        return None
    try:
        unit = getter(attribute)
    except Exception:
        return None
    text = str(unit).strip() if unit is not None else ""
    return text or None


def _description(obj: Any, attribute: str) -> str | None:
    getter = getattr(obj, "GetAttributeDescription", None)
    if not callable(getter):
        return None
    try:
        description = getter(attribute, 1)
    except TypeError:
        try:
            description = getter(attribute)
        except Exception:
            return None
    except Exception:
        return None
    text = str(description).strip() if description is not None else ""
    return text or None


def _unit_key(unit: str | None) -> str | None:
    if unit is None:
        return None
    key = (
        unit.strip()
        .lower()
        .replace(" ", "")
        .replace("p.u.", "pu")
        .replace("p.u", "pu")
        .replace("ohms", "ohm")
        .replace("Ω", "ohm")
        .replace("ω", "ohm")
    )
    aliases = {
        "kv": "kv",
        "v": "v",
        "km": "km",
        "m": "m",
        "ohm": "ohm",
        "ohm/km": "ohm_per_km",
        "ohmperkm": "ohm_per_km",
        "pu": "pu",
        "pu/km": "pu_per_km",
        "puperkm": "pu_per_km",
        "%": "percent",
        "deg": "degree",
        "degree": "degree",
        "degrees": "degree",
        "rad": "radian",
        "mw": "mw",
        "kw": "kw",
        "mvar": "mvar",
        "kvar": "kvar",
    }
    return aliases.get(key)


def _observation(obj: Any, attributes: Iterable[str]) -> dict[str, Any] | None:
    """Lee el primer atributo numérico finito y conserva toda su procedencia."""
    for attribute in attributes:
        value = pf_attr(obj, attribute)
        if not isinstance(value, (int, float)) or not isfinite(float(value)):
            continue
        reported = _reported_unit(obj, attribute)
        return {
            "value": float(value),
            "attribute": attribute,
            "reported_unit": reported,
            "canonical_unit": _unit_key(reported),
            "description": _description(obj, attribute),
            "object": _full_name(obj),
        }
    return None


def read_quantity(
    obj: Any,
    attributes: Iterable[str],
    *,
    target_unit: str,
) -> dict[str, Any] | None:
    """Lee y convierte una cantidad solo cuando la API confirma su unidad.

    El resultado conserva ``raw_value`` y ``reported_unit``; ``value`` queda
    expresado en ``target_unit``. No se aplica ninguna conversión si la unidad
    está ausente o no es compatible.
    """
    obs = _observation(obj, attributes)
    if obs is None:
        return None
    source_unit = obs.get("canonical_unit")
    conversions: dict[tuple[str, str], float] = {
        ("kv", "kv"): 1.0,
        ("v", "kv"): 1e-3,
        ("km", "km"): 1.0,
        ("m", "km"): 1e-3,
        ("ohm", "ohm"): 1.0,
        ("ohm_per_km", "ohm_per_km"): 1.0,
        ("pu", "pu"): 1.0,
        ("pu_per_km", "pu_per_km"): 1.0,
        ("degree", "degree"): 1.0,
        ("radian", "degree"): 180.0 / 3.141592653589793,
        ("mw", "mw"): 1.0,
        ("kw", "mw"): 1e-3,
        ("mvar", "mvar"): 1.0,
        ("kvar", "mvar"): 1e-3,
    }
    factor = conversions.get((str(source_unit), target_unit))
    if factor is None:
        return None
    return {
        **obs,
        "raw_value": obs["value"],
        "value": float(obs["value"]) * factor,
        "unit": target_unit,
    }


def _terminal(branch: Any, side: str) -> Any:
    connection = pf_attr(branch, side)
    if connection is None:
        return None
    terminal = pf_attr(connection, "cterm")
    return terminal if terminal is not None else connection


def _node_index(
    terminal: Any,
    *,
    by_identity: dict[int, int],
    by_full_name: dict[str, int],
) -> int | None:
    if terminal is None:
        return None
    direct = by_identity.get(id(terminal))
    if direct is not None:
        return direct
    return by_full_name.get(_full_name(terminal))


def _pair_impedance(line: Any) -> tuple[dict[str, Any] | None, list[str]]:
    """Obtiene R/X coherentes desde el elemento o su tipo.

    Se priorizan resultados calculados del elemento. Si se usan parámetros
    por kilómetro del tipo, la longitud también debe tener unidad verificable.
    """
    issues: list[str] = []
    direct_r = _observation(line, ("c:R1",))
    direct_x = _observation(line, ("c:X1",))
    if direct_r is not None and direct_x is not None:
        r_unit = direct_r.get("canonical_unit")
        x_unit = direct_x.get("canonical_unit")
        if r_unit == x_unit and r_unit in {"ohm", "pu"}:
            return {
                "r": direct_r,
                "x": direct_x,
                "unit": r_unit,
                "derivation": "direct_calculated_attributes",
            }, issues
        issues.append("direct_impedance_unit_missing_or_incompatible")

    line_type = pf_attr(line, "typ_id")
    if line_type is None:
        issues.append("missing_typ_id")
        return None, issues
    type_r = _observation(line_type, ("rline",))
    type_x = _observation(line_type, ("xline",))
    length = _observation(line, ("dline",))
    if type_r is None or type_x is None:
        issues.append("missing_type_rline_or_xline")
        return None, issues
    if length is None:
        issues.append("missing_line_length")
        return None, issues

    r_unit = type_r.get("canonical_unit")
    x_unit = type_x.get("canonical_unit")
    length_unit = length.get("canonical_unit")
    if length_unit not in {"km", "m"}:
        issues.append("line_length_unit_missing_or_unsupported")
        return None, issues
    length_km = float(length["value"]) * (1.0 if length_unit == "km" else 1e-3)
    if length_km <= 0:
        issues.append("line_length_not_positive")
        return None, issues
    if r_unit != x_unit or r_unit not in {"ohm_per_km", "pu_per_km"}:
        issues.append("type_impedance_unit_missing_or_incompatible")
        return None, issues

    total_unit = "ohm" if r_unit == "ohm_per_km" else "pu"
    return {
        "r": type_r,
        "x": type_x,
        "length": {**length, "value_km": length_km, "unit": "km"},
        "r_total": float(type_r["value"]) * length_km,
        "x_total": float(type_x["value"]) * length_km,
        "unit": total_unit,
        "derivation": "type_per_length_times_verified_length",
    }, issues


def _attribute_report(lines: list[dict[str, Any]]) -> dict[str, Any]:
    fields = ("resistance", "reactance", "length")
    report: dict[str, Any] = {}
    for field_name in fields:
        observations: list[dict[str, Any]] = []
        for line in lines:
            provenance = line.get("provenance") or {}
            item = provenance.get(field_name)
            if isinstance(item, dict):
                observations.append(item)
        report[field_name] = {
            "records_with_value": len(observations),
            "attributes_observed": sorted(
                {str(item.get("attribute")) for item in observations if item.get("attribute")}
            ),
            "reported_units_observed": sorted(
                {
                    str(item.get("reported_unit"))
                    for item in observations
                    if item.get("reported_unit")
                }
            ),
        }
    return report


def extract_topology_from_bridge(
    bridge: Any,
    *,
    system_base_mva: float | None = None,
    include_out_of_service: bool = False,
) -> dict[str, Any]:
    """Extrae barras y líneas con reporte de cobertura y unidades.

    ``system_base_mva`` es deliberadamente opcional. Las impedancias físicas
    solo se convierten a pu cuando la base es positiva y las dos barras tienen
    la misma tensión nominal verificada. Sin esos datos se conservan en ohmios
    y ``per_unit.status`` explica por qué no hubo conversión.
    """
    if system_base_mva is not None and (
        not isinstance(system_base_mva, (int, float))
        or not isfinite(float(system_base_mva))
        or float(system_base_mva) <= 0
    ):
        raise ValueError("system_base_mva debe ser un número positivo")

    buses = list(getattr(bridge.cache, "buses", None) or [])
    cached_lines = list(getattr(bridge.cache, "lines", None) or [])
    by_identity = {id(bus): index for index, bus in enumerate(buses)}
    by_full_name = {_full_name(bus): index for index, bus in enumerate(buses)}

    nodes: list[dict[str, Any]] = []
    for index, bus in enumerate(buses):
        nominal_voltage = read_quantity(bus, ("uknom",), target_unit="kv")
        nodes.append(
            {
                "id": _full_name(bus),
                "name": object_name(bus),
                "index": index,
                "attributes": {"nominal_voltage": nominal_voltage},
                "out_of_service": bool(pf_attr(bus, "outserv", default=0)),
            }
        )

    lines: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    omissions: list[dict[str, Any]] = []
    parameter_issues: list[dict[str, Any]] = []
    endpoints_resolved = 0
    impedance_complete = 0
    pu_complete = 0

    for line in cached_lines:
        line_id = _full_name(line)
        out_of_service = bool(pf_attr(line, "outserv", default=0))
        i = _node_index(
            _terminal(line, "bus1"), by_identity=by_identity, by_full_name=by_full_name
        )
        j = _node_index(
            _terminal(line, "bus2"), by_identity=by_identity, by_full_name=by_full_name
        )
        if i is None or j is None:
            omissions.append(
                {
                    "element": line_id,
                    "reason": "unresolved_terminal",
                    "resolved_bus1": i is not None,
                    "resolved_bus2": j is not None,
                }
            )
            continue
        endpoints_resolved += 1
        if include_out_of_service or not out_of_service:
            edges.append(
                {
                    "source": nodes[i]["id"],
                    "target": nodes[j]["id"],
                    "element": line_id,
                }
            )

        impedance, issues = _pair_impedance(line)
        entry: dict[str, Any] = {
            "id": line_id,
            "name": object_name(line),
            "from": i,
            "to": j,
            "source": nodes[i]["id"],
            "target": nodes[j]["id"],
            "out_of_service": out_of_service,
            "impedance_status": "partial",
        }
        if impedance is None:
            parameter_issues.append(
                {"element": line_id, "reason": "impedance_unavailable", "issues": issues}
            )
            lines.append(entry)
            continue

        unit = str(impedance["unit"])
        if impedance["derivation"] == "direct_calculated_attributes":
            r_total = float(impedance["r"]["value"])
            x_total = float(impedance["x"]["value"])
        else:
            r_total = float(impedance["r_total"])
            x_total = float(impedance["x_total"])
        entry["impedance_status"] = "complete"
        entry["impedance_unit"] = unit
        entry["impedance_derivation"] = impedance["derivation"]
        entry["provenance"] = {
            "resistance": impedance["r"],
            "reactance": impedance["x"],
            "length": impedance.get("length"),
        }
        impedance_complete += 1

        if unit == "pu":
            entry["r_pu"] = r_total
            entry["x_pu"] = x_total
            pu_complete += 1
        else:
            entry["r_ohm"] = r_total
            entry["x_ohm"] = x_total
            if system_base_mva is not None:
                from_voltage = (nodes[i].get("attributes") or {}).get("nominal_voltage")
                to_voltage = (nodes[j].get("attributes") or {}).get("nominal_voltage")
                if isinstance(from_voltage, dict) and isinstance(to_voltage, dict):
                    kv_i = float(from_voltage["value"])
                    kv_j = float(to_voltage["value"])
                    tolerance = max(1e-6, 1e-6 * max(abs(kv_i), abs(kv_j)))
                    if kv_i > 0 and abs(kv_i - kv_j) <= tolerance:
                        z_base_ohm = kv_i**2 / float(system_base_mva)
                        entry["r_pu"] = r_total / z_base_ohm
                        entry["x_pu"] = x_total / z_base_ohm
                        entry["per_unit_conversion"] = {
                            "status": "complete",
                            "system_base_mva": float(system_base_mva),
                            "voltage_base_kv": kv_i,
                            "impedance_base_ohm": z_base_ohm,
                            "formula": "Zbase_ohm = Vbase_kV^2 / Sbase_MVA",
                        }
                        pu_complete += 1
                    else:
                        parameter_issues.append(
                            {
                                "element": line_id,
                                "reason": "per_unit_voltage_bases_differ_or_invalid",
                                "from_kv": kv_i,
                                "to_kv": kv_j,
                            }
                        )
                else:
                    parameter_issues.append(
                        {
                            "element": line_id,
                            "reason": "per_unit_nominal_voltage_missing",
                        }
                    )
        lines.append(entry)

    total_lines = len(cached_lines)
    endpoint_ratio = endpoints_resolved / total_lines if total_lines else 1.0
    impedance_ratio = impedance_complete / total_lines if total_lines else 1.0
    requested_pu = system_base_mva is not None
    pu_status = (
        "not_requested"
        if not requested_pu
        else "complete"
        if pu_complete == endpoints_resolved
        else "partial"
    )
    complete = bool(buses) and endpoints_resolved == total_lines and impedance_complete == total_lines
    if requested_pu:
        complete = complete and pu_status == "complete"
    status = "complete" if complete else "partial"
    warnings: list[str] = []
    if not buses:
        warnings.append("No se encontraron barras ElmTerm en bridge.cache")
    if omissions:
        warnings.append(f"{len(omissions)} líneas sin terminales resolubles")
    if impedance_complete < endpoints_resolved:
        warnings.append(
            f"{endpoints_resolved - impedance_complete} líneas con R/X o unidades incompletas"
        )
    if not include_out_of_service:
        excluded = sum(1 for line in lines if line.get("out_of_service"))
        if excluded:
            warnings.append(f"{excluded} líneas fuera de servicio excluidas de edges")

    return {
        "schema_version": "flujos.powerfactory_topology/v1",
        "status": status,
        "nodes": nodes,
        "edges": edges,
        "lines": lines,
        "coverage": {
            "buses_total": len(buses),
            "buses_exported": len(nodes),
            "lines_total": total_lines,
            "lines_with_endpoints": endpoints_resolved,
            "lines_with_impedance": impedance_complete,
            "lines_with_per_unit_impedance": pu_complete,
            "endpoint_coverage_ratio": endpoint_ratio,
            "impedance_coverage_ratio": impedance_ratio,
        },
        "attributes": {
            "node_nominal_voltage": {
                "candidate_attributes": ["uknom"],
                "required_unit": "kV (or convertible V)",
                "records_with_value": sum(
                    1
                    for node in nodes
                    if isinstance((node.get("attributes") or {}).get("nominal_voltage"), dict)
                ),
            },
            **_attribute_report(lines),
        },
        "units": {
            "physical_impedance": "ohm",
            "per_unit_impedance": "pu",
            "nominal_voltage": "kV",
            "system_base": "MVA",
            "policy": "accepted only when GetAttributeUnit confirms a supported unit",
        },
        "per_unit": {
            "status": pu_status,
            "system_base_mva": float(system_base_mva) if system_base_mva is not None else None,
        },
        "omissions": omissions,
        "parameter_issues": parameter_issues,
        "warnings": warnings,
    }


__all__ = ["extract_topology_from_bridge", "read_quantity"]
