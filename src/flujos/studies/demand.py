"""Export de cargas / demanda (ElmLod) para planificación."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flujos.contracts import StudyStatus
from flujos.studies._helpers import (
    P_MEASURED_ATTRS,
    P_SETPOINT_ATTRS,
    Q_SETPOINT_ATTRS,
    base_result,
    load_effective_pq,
    load_scale_factor,
    object_name,
    pf_attr,
    safe_attr,
)

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge

# Los nombres de atributo P/Q viven en `_helpers` para que demanda,
# confiabilidad, siting y estabilidad de tensión lean exactamente lo mismo.
_GROWTH_NAMES = (
    "scale",
    "pscale",
    "qscale",
    "growth",
    "p_growth",
    "q_growth",
    "ciYear",
    "ciP",
    "ciQ",
)


def _bus_name(load: Any) -> str | None:
    for attr in ("bus1", "cBus1", "cpBus"):
        bus = safe_attr(load, attr)
        if bus is not None:
            return object_name(bus)
    return None


def _growth_fields(load: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in _GROWTH_NAMES:
        val = pf_attr(load, name)
        if val is not None and not callable(val):
            out[name] = val
    # Curvas / características vinculadas
    for attr in ("pcharac", "qcharac", "cpCharac", "pQLimitation"):
        ref = safe_attr(load, attr)
        if ref is not None:
            out[attr] = object_name(ref) if hasattr(ref, "loc_name") else str(ref)
    return out


def collect_load_records(bridge: PowerFactoryBridge) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Extrae P/Q (resultado o setpoint) y atributos de crecimiento de ElmLod.
    No inventa valores: si un atributo no existe, queda None / omitido.

    Compatible con escritura vía `flujos.bridge.data_import` (plini/qlini/scale):
    tras import, p_set_mw / growth.scale deben reflejar los valores cargados.
    """
    bridge.refresh_network_cache()
    loads = list(bridge.cache.loads)
    if not loads:
        loads = list(bridge.app.GetCalcRelevantObjects("ElmLod") or [])

    records: list[dict[str, Any]] = []
    p_sum = 0.0
    q_sum = 0.0
    n_with_p = 0
    n_with_result_p = 0
    n_with_growth = 0
    n_outserv = 0

    for load in loads:
        # P/Q *efectivos*: resultado LDF si existe, si no setpoint·scale
        # (DIgSILENT TechRef General Load: P = scale·P0). Nunca el setpoint
        # nominal crudo, que ignoraría el escalado de carga del escenario.
        p, q = load_effective_pq(load)
        # Distinguir resultado de flujo vs setpoint nominal
        p_result = pf_attr(load, *P_MEASURED_ATTRS)
        p_set = pf_attr(load, *P_SETPOINT_ATTRS)
        q_set = pf_attr(load, *Q_SETPOINT_ATTRS)
        outserv = pf_attr(load, "outserv")
        growth = _growth_fields(load)
        if growth:
            n_with_growth += 1
        if outserv in (1, True, "1"):
            n_outserv += 1
        if isinstance(p, (int, float)):
            p_sum += float(p)
            n_with_p += 1
        if isinstance(p_result, (int, float)):
            n_with_result_p += 1
        if isinstance(q, (int, float)):
            q_sum += float(q)

        records.append(
            {
                "element": object_name(load),
                "class": "ElmLod",
                "bus": _bus_name(load),
                "p_mw": p,
                "q_mvar": q,
                "p_set_mw": p_set,
                "q_set_mvar": q_set,
                "p_result_mw": p_result,
                "scale": load_scale_factor(load),
                "outserv": outserv,
                "growth": growth or None,
            }
        )

    summary = {
        "n_loads": len(records),
        "n_with_p": n_with_p,
        "n_with_result_p": n_with_result_p,
        "n_with_growth_attrs": n_with_growth,
        "n_outserv": n_outserv,
        "p_total_mw": round(p_sum, 6) if n_with_p else None,
        "q_total_mvar": round(q_sum, 6) if n_with_p else None,
        "data_complete": n_with_p > 0,
        "note": (
            "p_mw/q_mvar = potencia efectiva (resultado LDF m:P, o "
            "setpoint·scale si aún no se corrió flujo); p_set_mw/q_set_mvar = "
            "setpoint nominal sin escalar. Crecimiento solo si el modelo "
            "expone scale/growth/ci*."
        ),
    }
    return records, summary


def run(bridge: PowerFactoryBridge) -> dict[str, Any]:
    records, summary = collect_load_records(bridge)
    result = base_result(
        "demand",
        bridge,
        message=(
            f"Export demanda: {summary['n_loads']} ElmLod, "
            f"P_total={summary.get('p_total_mw')} MW, "
            f"con_crecimiento={summary['n_with_growth_attrs']}"
        ),
    )
    result["records"] = records
    result["summary"] = summary
    if not summary.get("data_complete"):
        result["ok"] = False
        result["status"] = (
            StudyStatus.NOT_APPLICABLE.value
            if summary.get("n_loads", 0) == 0
            else StudyStatus.PARTIAL.value
        )
        result["warning"] = (
            "No se leyeron P/Q en ElmLod (modelo sin cargas relevantes o "
            "atributos no accesibles en este study case)."
        )
        result["message"] = result["warning"]
    elif summary["n_with_growth_attrs"] == 0:
        result["ok"] = False
        result["status"] = StudyStatus.PARTIAL.value
        result["warning"] = (
            "Cargas exportadas sin atributos de crecimiento/proyección "
            "(scale/growth/ci*). La proyección anual probablemente vive en "
            "Operation Scenarios / variaciones, no en ElmLod."
        )
    else:
        result["ok"] = True
        result["status"] = StudyStatus.SUCCESS.value
    valid = int(summary.get("n_with_p") or 0)
    total = int(summary.get("n_loads") or 0)
    result["coverage"] = {
        "loads_total": total,
        "loads_with_power": valid,
        "loads_with_growth": int(summary.get("n_with_growth_attrs") or 0),
        "ratio": valid / total if total else 0.0,
    }
    result["data_quality"] = {
        "complete": result["status"] == StudyStatus.SUCCESS.value,
        "records_total": len(records),
        "records_valid": valid,
        "records_missing": max(0, total - valid),
    }
    return result
