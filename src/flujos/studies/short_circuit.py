"""Cortocircuito (ComShc)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flujos.contracts import StudyStatus
from flujos.studies._helpers import base_result, object_name, pf_attr, safe_attr

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge


_CAPACITY_ATTRS = (
    "interrupting_capacity_ka",
    "breaking_capacity_ka",
    "rated_breaking_current_ka",
    "i_break_ka",
    "Icu",
    "Icn",
    "Isc",
    "Ibreak",
)
_DUTY_ATTRS = (
    "fault_duty_ka",
    "short_circuit_duty_ka",
    "m:Ikss",
    "m:Ishc",
    "c:Ikss",
)


def _set_status(result: dict[str, Any], status: StudyStatus) -> None:
    result["status"] = status.value
    result["ok"] = status is StudyStatus.SUCCESS


def _attribute_unit(obj: Any, name: str) -> str | None:
    getter = getattr(obj, "GetAttributeUnit", None)
    if not callable(getter):
        return None
    try:
        unit = getter(name)
    except Exception:
        return None
    return str(unit).strip() if unit else None


def _current_metric(obj: Any, names: tuple[str, ...]) -> dict[str, Any] | None:
    """Extrae corriente y solo la convierte si la unidad está identificada."""
    if obj is None:
        return None
    for name in names:
        value = pf_attr(obj, name)
        if not isinstance(value, (int, float)):
            continue
        unit = _attribute_unit(obj, name)
        unit_key = unit.lower().replace(" ", "") if unit else ""
        if "ka" in unit_key or name.lower().endswith("_ka"):
            value_ka: float | None = float(value)
            unit_verified = True
        elif unit_key in {"a", "amp", "amps", "ampere", "amperes"}:
            value_ka = float(value) / 1000.0
            unit_verified = True
        else:
            value_ka = None
            unit_verified = False
        return {
            "raw_value": float(value),
            "value_ka": value_ka,
            "attribute": name,
            "unit": unit,
            "unit_verified": unit_verified,
        }
    return None


def _capacity_metric(obj: Any) -> dict[str, Any] | None:
    metric = _current_metric(obj, _CAPACITY_ATTRS)
    if metric is not None:
        metric["owner"] = "element"
        return metric
    typ = pf_attr(obj, "typ_id")
    metric = _current_metric(typ, _CAPACITY_ATTRS)
    if metric is not None:
        metric["owner"] = "type"
    return metric


def _class_name(obj: Any, default: str) -> str:
    getter = getattr(obj, "GetClassName", None)
    if callable(getter):
        try:
            return str(getter() or default)
        except Exception:
            pass
    return default


def _connected_bus_names(device: Any) -> set[str]:
    names: set[str] = set()
    for attr in ("bus1", "bus2", "cubicle", "fold_id"):
        ref = pf_attr(device, attr)
        if ref is None:
            continue
        terminal = pf_attr(ref, "cterm", default=ref)
        name = object_name(terminal)
        if name and name != "unknown":
            names.add(name)
    return names


def run(bridge: PowerFactoryBridge) -> dict[str, Any]:
    result = base_result("short_circuit", bridge, message="")
    warnings: list[str] = []
    try:
        cmd = bridge._get_command("ComShc")
    except Exception as exc:
        _set_status(result, StudyStatus.NOT_AVAILABLE)
        result["message"] = f"ComShc no disponible o no licenciado: {exc}"
        result["warnings"] = [result["message"]]
        result["calculation_method"] = "powerfactory_comshc_configured_method"
        result["command_used"] = None
        result["coverage"] = {
            "buses_total": len(bridge.cache.buses),
            "buses_with_ikss": 0,
            "interrupting_capacity_checks": 0,
            "ratio": 0.0,
        }
        result["input_assumptions"] = [
            "El método y estándar exactos deben confirmarse en la configuración de ComShc."
        ]
        result["validation_level"] = "unvalidated"
        result["data_quality"] = {
            "complete": False,
            "records_total": 0,
            "records_valid": 0,
            "records_missing": len(bridge.cache.buses),
        }
        return result

    options_applied: dict[str, Any] = {}
    for attr, value in (
        ("iopt_mde", 1),  # IEC / método según instalación
        ("iopt_allbus", 1),
    ):
        if hasattr(cmd, attr):
            try:
                setattr(cmd, attr, value)
                options_applied[attr] = value
            except Exception:
                warnings.append(f"No se pudo configurar ComShc.{attr}={value}.")

    try:
        bridge._execute(cmd, "ComShc (cortocircuito)")
    except Exception as exc:
        _set_status(result, StudyStatus.FAILED)
        result["message"] = f"ComShc falló: {exc}"
        result["error"] = str(exc)
        result["error_detail"] = {"type": type(exc).__name__, "detail": str(exc)}
        result["warnings"] = warnings
        result["calculation_method"] = "powerfactory_comshc_configured_method"
        result["command_used"] = "ComShc"
        result["coverage"] = {
            "buses_total": len(bridge.cache.buses),
            "buses_with_ikss": 0,
            "interrupting_capacity_checks": 0,
            "ratio": 0.0,
        }
        result["input_assumptions"] = [
            "El método y estándar exactos deben confirmarse en la configuración de ComShc."
        ]
        result["validation_level"] = "execution_failed"
        result["data_quality"] = {
            "complete": False,
            "records_total": 0,
            "records_valid": 0,
            "records_missing": len(bridge.cache.buses),
        }
        return result

    result["message"] = "ComShc ejecutado"
    records: list[dict[str, Any]] = []
    violations: list[str] = []
    bus_ikss: dict[str, float] = {}
    active_buses = 0
    buses_with_ikss = 0
    capacity_checks = 0
    unchecked_capacity_candidates = 0

    for bus in bridge.cache.buses:
        ikss = safe_attr(bus, "m:Ikss")
        ip = safe_attr(bus, "m:Ip")
        skss = safe_attr(bus, "m:Skss")
        out_of_service = safe_attr(bus, "outserv")
        name = object_name(bus)
        if out_of_service not in (1, True):
            active_buses += 1
        valid_ikss = isinstance(ikss, (int, float)) and float(ikss) > 0
        if valid_ikss:
            bus_ikss[name] = float(ikss)
            if out_of_service not in (1, True):
                buses_with_ikss += 1
        elif out_of_service not in (1, True):
            warnings.append(f"Ikss ausente, nulo o negativo en barra activa {name}.")

        record: dict[str, Any] = {
            "element": name,
            "class": "ElmTerm",
            "ikss_ka": ikss,
            "ip_ka": ip,
            "skss_mva": skss,
            "out_of_service": out_of_service,
            "interrupting_capacity_checked": False,
            "interrupting_capacity_ok": None,
        }
        capacity = _capacity_metric(bus)
        if capacity is not None:
            record["interrupting_capacity_raw"] = capacity["raw_value"]
            record["interrupting_capacity_ka"] = capacity["value_ka"]
            record["interrupting_capacity_source"] = (
                f"{capacity['owner']}:{capacity['attribute']}"
            )
            if valid_ikss and capacity["value_ka"] is not None:
                ok = float(ikss) <= float(capacity["value_ka"])
                record["interrupting_capacity_checked"] = True
                record["interrupting_capacity_ok"] = ok
                capacity_checks += 1
                if not ok:
                    violations.append(
                        f"Ikss excede capacidad interruptiva en {name}: "
                        f"{float(ikss):.3f} kA > {float(capacity['value_ka']):.3f} kA"
                    )
            else:
                unchecked_capacity_candidates += 1
                warnings.append(
                    f"No se pudo validar capacidad interruptiva en {name}: "
                    "falta Ikss positivo o unidad verificable."
                )
        records.append(record)

    # Algunos modelos guardan la capacidad en ElmCoup/StaSwitch o en su tipo.
    for device in list(getattr(bridge.cache, "couplers", None) or []):
        capacity = _capacity_metric(device)
        duty = _current_metric(device, _DUTY_ATTRS)
        connected = _connected_bus_names(device)
        connected_duties = [bus_ikss[name] for name in connected if name in bus_ikss]
        if duty is None and connected_duties:
            duty = {
                "raw_value": max(connected_duties),
                "value_ka": max(connected_duties),
                "attribute": "connected_bus:m:Ikss",
                "unit": "kA",
                "unit_verified": True,
            }
        if capacity is None and duty is None:
            continue

        device_record: dict[str, Any] = {
            "element": object_name(device),
            "class": _class_name(device, "interrupting_device"),
            "type": "fault_interrupting_device",
            "connected_buses": sorted(connected),
            "fault_duty_ka": duty.get("value_ka") if duty else None,
            "fault_duty_source": duty.get("attribute") if duty else None,
            "interrupting_capacity_ka": capacity.get("value_ka") if capacity else None,
            "interrupting_capacity_source": (
                f"{capacity['owner']}:{capacity['attribute']}" if capacity else None
            ),
            "interrupting_capacity_checked": False,
            "interrupting_capacity_ok": None,
        }
        if capacity is not None and duty is not None:
            if capacity["value_ka"] is not None and duty["value_ka"] is not None:
                ok = float(duty["value_ka"]) <= float(capacity["value_ka"])
                device_record["interrupting_capacity_checked"] = True
                device_record["interrupting_capacity_ok"] = ok
                capacity_checks += 1
                if not ok:
                    violations.append(
                        f"Deber de cortocircuito excede capacidad interruptiva en "
                        f"{object_name(device)}: {float(duty['value_ka']):.3f} kA > "
                        f"{float(capacity['value_ka']):.3f} kA"
                    )
            else:
                unchecked_capacity_candidates += 1
                warnings.append(
                    f"Capacidad/deber de {object_name(device)} sin unidad verificable; "
                    "no se infiere cumplimiento."
                )
        elif capacity is not None:
            unchecked_capacity_candidates += 1
            warnings.append(
                f"Capacidad disponible en {object_name(device)}, pero no hay deber de falla "
                "asociable; no se infiere cumplimiento."
            )
        records.append(device_record)

    if active_buses == 0:
        status = StudyStatus.NOT_APPLICABLE
    elif buses_with_ikss < active_buses:
        status = StudyStatus.PARTIAL
    elif capacity_checks == 0 or unchecked_capacity_candidates:
        # El cálculo de falla puede estar completo, pero la adecuación de equipos no.
        status = StudyStatus.PARTIAL
    else:
        status = StudyStatus.SUCCESS
    _set_status(result, status)

    if capacity_checks == 0:
        warnings.append(
            "No se encontró capacidad interruptiva con unidad verificable; "
            "el resultado no declara adecuación de interruptores."
        )

    result["records"] = records
    result["violations"] = violations
    result["warnings"] = warnings
    result["calculation_method"] = "powerfactory_comshc_configured_method"
    result["command_used"] = "ComShc"
    result["coverage"] = {
        "buses_total": len(bridge.cache.buses),
        "buses_active": active_buses,
        "buses_with_ikss": buses_with_ikss,
        "interrupting_capacity_checks": capacity_checks,
        "unchecked_capacity_candidates": unchecked_capacity_candidates,
        "ratio": buses_with_ikss / active_buses if active_buses else 0.0,
    }
    result["input_assumptions"] = [
        "iopt_mde=1 se registra como opción de PowerFactory; no se afirma una edición IEC específica.",
        "La capacidad solo se compara cuando la unidad es kA/A o el atributo termina en _ka.",
        "Para dispositivos sin deber propio se usa el mayor Ikss de sus barras conectadas.",
    ]
    result["validation_level"] = (
        "fault_current_and_interrupting_capacity_check"
        if capacity_checks
        else "fault_current_only_no_equipment_compliance"
    )
    valid_records = sum(
        (
            isinstance(record.get("ikss_ka"), (int, float))
            and float(record["ikss_ka"]) > 0
        )
        or record.get("interrupting_capacity_checked") is True
        for record in records
    )
    result["data_quality"] = {
        "complete": status is StudyStatus.SUCCESS,
        "records_total": len(records),
        "records_valid": valid_records,
        "records_missing": len(records) - valid_records,
    }
    result["summary"] = {
        "command_used": "ComShc",
        "command_options": options_applied,
        "n_buses": len(bridge.cache.buses),
        "n_violations": len(violations),
        "coverage": result["coverage"],
        "validation_level": result["validation_level"],
        "interrupting_capacity_assessed": capacity_checks > 0,
    }
    return result
