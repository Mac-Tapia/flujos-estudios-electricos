"""Coordinación de protecciones según normativa COES."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flujos.contracts import StudyStatus
from flujos.studies._helpers import base_result, object_name, pf_attr, safe_attr

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge


def _set_status(result: dict[str, Any], status: StudyStatus) -> None:
    result["status"] = status.value
    result["ok"] = status is StudyStatus.SUCCESS


def run(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """
    Ejecuta el comando de protecciones disponible o, si no está en el study case,
    inventaria relés del modelo (criterios COES viven en la configuración del proyecto).
    """
    result = base_result("protection_coordination", bridge)
    records: list[dict[str, Any]] = []
    violations: list[str] = []

    cmd = None
    used = ""
    last: Exception | None = None

    # La resolución centralizada respeta allow_command_creation=False en
    # pruebas/golden y evita que GetFromStudyCase cree objetos implícitamente.
    for name in ("ComProtect", "ComTimeovercurrent", "ComCt"):
        try:
            cmd = bridge._get_command(name)
            used = name
            break
        except Exception as exc:
            last = exc

    if cmd is None:
        detail = f" Detalle: {last}" if last else ""
        result["message"] = (
            "ComProtect no está en este study case; se exporta inventario de relés "
            f"del modelo para análisis COES offline.{detail}"
        )
        for relay in bridge.cache.relays:
            records.append(
                {
                    "element": object_name(relay),
                    "class": "ElmRelay",
                    "type": safe_attr(relay, "typ_id") or safe_attr(relay, "fold_id"),
                    "out_of_service": safe_attr(relay, "outserv"),
                }
            )
        status = StudyStatus.PARTIAL if records else StudyStatus.NOT_AVAILABLE
        _set_status(result, status)
        result["records"] = records
        result["calculation_method"] = "relay_inventory_only"
        result["command_used"] = None
        result["coverage"] = {
            "relays_total": len(records),
            "relays_with_results": 0,
            "coordination_executed": False,
            "coordination_pairs_validated": 0,
            "ratio": 0.0,
        }
        result["input_assumptions"] = [
            "El inventario no demuestra selectividad ni coordinación primario/respaldo.",
            "Los ajustes normativos permanecen en los objetos del modelo PowerFactory.",
        ]
        result["validation_level"] = "inventory_only"
        result["data_quality"] = {
            "complete": False,
            "records_total": len(records),
            "records_valid": len(records),
            "records_missing": 0,
        }
        result["summary"] = {
            "command_used": None,
            "n_relays": len(records),
            "normative_ref": "COES (configuración del proyecto)",
            "mode": "relay_inventory",
            "coverage": result["coverage"],
            "validation_level": result["validation_level"],
        }
        return result

    try:
        bridge._execute(cmd, f"{used} (protecciones/COES)")
    except Exception as exc:
        _set_status(result, StudyStatus.FAILED)
        result["message"] = f"{used} falló: {exc}"
        result["error"] = str(exc)
        result["error_detail"] = {"type": type(exc).__name__, "detail": str(exc)}
        result["calculation_method"] = "powerfactory_native_protection_command"
        result["command_used"] = used
        result["coverage"] = {
            "relays_total": len(bridge.cache.relays),
            "relays_with_results": 0,
            "coordination_executed": False,
            "coordination_pairs_validated": 0,
            "ratio": 0.0,
        }
        result["input_assumptions"] = [
            "Los ajustes y eventos de protección están configurados en el Study Case."
        ]
        result["validation_level"] = "execution_failed"
        result["data_quality"] = {
            "complete": False,
            "records_total": 0,
            "records_valid": 0,
            "records_missing": len(bridge.cache.relays),
        }
        return result

    result["message"] = f"{used} ejecutado (criterios COES del modelo)"

    for relay in bridge.cache.relays:
        trip = pf_attr(relay, "s:Trip", "m:Trip")
        ttrip = pf_attr(relay, "s:ttrip", "m:ttrip")
        records.append(
            {
                "element": object_name(relay),
                "class": "ElmRelay",
                "trip": trip,
                "t_trip_s": ttrip,
                "out_of_service": safe_attr(relay, "outserv"),
            }
        )
        if trip in (1, True) and isinstance(ttrip, (int, float)) and ttrip < 0:
            violations.append(f"tiempo de disparo inválido en {object_name(relay)}")

    active_records = [record for record in records if record.get("out_of_service") not in (1, True)]
    records_with_results = sum(
        record.get("trip") is not None or record.get("t_trip_s") is not None
        for record in active_records
    )
    if not active_records:
        status = StudyStatus.NOT_APPLICABLE
    else:
        # Leer disparos individuales no demuestra coordinación. Hasta construir
        # y validar pares primario/respaldo, el estudio completo es parcial.
        status = StudyStatus.PARTIAL
    _set_status(result, status)

    result["records"] = records
    result["violations"] = violations
    result["calculation_method"] = "powerfactory_native_protection_command"
    result["command_used"] = used
    result["coverage"] = {
        "relays_total": len(records),
        "relays_active": len(active_records),
        "relays_with_results": records_with_results,
        "coordination_executed": True,
        # Este runner todavía no construye pares primario/respaldo ni sus márgenes.
        "coordination_pairs_validated": 0,
        "ratio": records_with_results / len(active_records) if active_records else 0.0,
    }
    result["input_assumptions"] = [
        "Los ajustes, curvas y eventos de protección están configurados en el Study Case.",
        "La ejecución nativa no implica cumplimiento integral sin validar pares primario/respaldo.",
    ]
    result["warnings"] = [
        "No se validaron pares primario/respaldo ni sus márgenes de coordinación."
    ]
    result["validation_level"] = "native_command_result_screening"
    result["data_quality"] = {
        "complete": False,
        "records_total": len(records),
        "records_valid": records_with_results,
        "records_missing": max(0, len(active_records) - records_with_results),
    }
    result["summary"] = {
        "command_used": used,
        "n_relays": len(records),
        "n_violations": len(violations),
        "normative_ref": "COES (configuración del proyecto)",
        "coverage": result["coverage"],
        "validation_level": result["validation_level"],
    }
    return result
