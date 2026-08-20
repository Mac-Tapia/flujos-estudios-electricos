"""Confiabilidad (ComRel) — calidad de producto y de suministro."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flujos.contracts import StudyStatus
from flujos.studies._helpers import (
    base_result,
    collect_pf_messages,
    object_name,
    pf_attr,
    safe_attr,
)

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge

# Prefijos / nombres usados por distintas versiones y modos ComRel
_INDEX_VARIANTS: dict[str, tuple[str, ...]] = {
    "saidi": ("m:SAIDI", "r:SAIDI", "c:SAIDI", "b:SAIDI", "SAIDI", "saidi"),
    "saifi": ("m:SAIFI", "r:SAIFI", "c:SAIFI", "b:SAIFI", "SAIFI", "saifi"),
    "asai": ("m:ASAI", "r:ASAI", "c:ASAI", "b:ASAI", "ASAI", "asai"),
    "ens": ("m:ENS", "r:ENS", "c:ENS", "b:ENS", "ENS", "ens", "m:EENS", "EENS"),
    "caidi": ("m:CAIDI", "r:CAIDI", "CAIDI"),
    "asui": ("m:ASUI", "r:ASUI", "ASUI"),
}

_FAILURE_RATE_ATTRS = (
    "lam",
    "lambda",
    "failrate",
    "nfail",
    "mttr",
    "mttf",
    "dur",
    "fout",
    "irelmode",
)


def _read_indices(obj: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, names in _INDEX_VARIANTS.items():
        val = pf_attr(obj, *names)
        if val is not None:
            out[key] = val
    return out


def _probe_reliability_data(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """
    Detecta si el modelo tiene datos de falla/reparación para ComRel.

    Tras `scripts/import_digsilent_data.py --reliability-assets …`, este probe
    debería ver n_lines_with_failure_attrs > 0 si los attrs candidatos
    (nfail/fout/lam/mttr/…) existen en la versión PF.
    """
    n_lines_with_rate = 0
    n_loads_checked = 0
    sample_attrs: list[str] = []

    lines = list(bridge.cache.lines)[:200] or list(
        bridge.app.GetCalcRelevantObjects("ElmLne") or []
    )[:200]
    for line in lines:
        for attr in _FAILURE_RATE_ATTRS:
            val = pf_attr(line, attr)
            if val is not None and val != 0 and val != "":
                n_lines_with_rate += 1
                if attr not in sample_attrs:
                    sample_attrs.append(attr)
                break
        # TypLne / datos de tipo
        typ = safe_attr(line, "typ_id") or safe_attr(line, "pType")
        if typ is not None:
            for attr in _FAILURE_RATE_ATTRS:
                val = pf_attr(typ, attr)
                if val is not None and val != 0 and val != "":
                    n_lines_with_rate += 1
                    tag = f"typ.{attr}"
                    if tag not in sample_attrs:
                        sample_attrs.append(tag)
                    break

    loads = list(bridge.cache.loads)[:100]
    for load in loads:
        n_loads_checked += 1
        idxs = _read_indices(load)
        if idxs:
            sample_attrs.extend(f"load.{k}" for k in idxs if f"load.{k}" not in sample_attrs)

    # Sets / comandos auxiliares de confiabilidad en el study case
    rel_sets: list[str] = []
    sc = bridge.app.GetActiveStudyCase()
    if sc is not None:
        try:
            for obj in sc.GetContents("*.Set*", 1) or []:
                name = object_name(obj)
                cls = ""
                try:
                    cls = obj.GetClassName() or ""
                except Exception:
                    pass
                blob = f"{cls} {name}".lower()
                if "rel" in blob:
                    rel_sets.append(f"{cls}:{name}")
        except Exception:
            pass

    has_data = n_lines_with_rate > 0 or bool(rel_sets)
    return {
        "n_lines_with_failure_attrs": n_lines_with_rate,
        "n_loads_checked": n_loads_checked,
        "rel_sets_in_study_case": rel_sets[:20],
        "sample_attrs_found": sample_attrs[:20],
        "model_seems_configured": has_data,
    }


def _collect_from_objects(
    objects: list[Any], class_name: str
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for obj in objects:
        idxs = _read_indices(obj)
        if not idxs:
            continue
        records.append(
            {
                "element": object_name(obj),
                "class": class_name,
                **idxs,
            }
        )
    return records


def _indices_all_zero(records: list[dict[str, Any]]) -> bool:
    if not records:
        return True
    keys = ("saidi", "saifi", "asai", "ens", "caidi", "asui")
    saw_numeric = False
    for rec in records:
        for k in keys:
            v = rec.get(k)
            if isinstance(v, (int, float)):
                saw_numeric = True
                if v != 0:
                    return False
    return saw_numeric or not records


def _command_name(command: Any) -> str:
    getter = getattr(command, "GetClassName", None)
    if callable(getter):
        try:
            return str(getter() or "ComRel")
        except Exception:
            pass
    return "ComRel"


def _optional_block_complete(block: dict[str, Any]) -> bool:
    """Un bloque deshabilitado no penaliza; uno habilitado exige éxito real."""
    if block.get("enabled") is False:
        return True
    return (
        block.get("ok") is True
        and block.get("status") == StudyStatus.SUCCESS.value
    )


def run(bridge: PowerFactoryBridge) -> dict[str, Any]:
    result = base_result("reliability", bridge, message="")
    # ComRel es el comando típico; algunas instalaciones usan variantes
    cmd = None
    last_err: Exception | None = None
    for class_name in ("ComRel", "ComReliability"):
        try:
            cmd = bridge._get_command(class_name)
            break
        except Exception as exc:
            last_err = exc
    if cmd is None:
        detail = str(last_err or "ComRel no disponible")
        result.update(
            {
                "status": StudyStatus.NOT_AVAILABLE.value,
                "ok": False,
                "message": f"ComRel no disponible o no licenciado: {detail}",
                "records": [],
                "violations": [],
                "command_used": None,
                "calculation_method": "powerfactory_comrel",
                "validation_level": "unvalidated",
                "coverage": {"records_with_indices": 0, "ratio": 0.0},
                "data_quality": {
                    "complete": False,
                    "records_total": 0,
                    "records_valid": 0,
                    "records_missing": len(bridge.cache.loads),
                },
            }
        )
        return result

    model_probe = _probe_reliability_data(bridge)
    try:
        bridge._execute(cmd, "ComRel (confiabilidad)")
    except Exception as exc:
        result.update(
            {
                "status": StudyStatus.FAILED.value,
                "ok": False,
                "message": f"ComRel falló: {exc}",
                "error": str(exc),
                "error_detail": {"type": type(exc).__name__, "detail": str(exc)},
                "records": [],
                "violations": [],
                "command_used": _command_name(cmd),
                "calculation_method": "powerfactory_comrel",
                "validation_level": "execution_failed",
                "coverage": {"records_with_indices": 0, "ratio": 0.0},
                "data_quality": {
                    "complete": False,
                    "records_total": 0,
                    "records_valid": 0,
                    "records_missing": len(bridge.cache.loads),
                },
            }
        )
        return result
    pf_messages = collect_pf_messages(bridge.app, limit=25)

    bridge.refresh_network_cache()
    result["message"] = "ComRel ejecutado"
    records: list[dict[str, Any]] = []
    violations: list[str] = []

    # Índices en barras / cargas / gens; también en el propio comando
    records.extend(_collect_from_objects(list(bridge.cache.buses), "ElmTerm"))
    records.extend(_collect_from_objects(list(bridge.cache.loads), "ElmLod"))
    records.extend(_collect_from_objects(list(bridge.cache.generators), "ElmSym"))

    cmd_idxs = _read_indices(cmd)
    if cmd_idxs:
        records.append({"element": "ComRel", "class": "ComRel", **cmd_idxs})

    # Resultados globales a veces viven en carpetas Rel* del estudio
    sc = bridge.app.GetActiveStudyCase()
    if sc is not None:
        try:
            for obj in sc.GetContents("*", 1) or []:
                try:
                    cls = obj.GetClassName() or ""
                except Exception:
                    cls = ""
                if "Rel" not in cls and "Rel" not in object_name(obj):
                    continue
                idxs = _read_indices(obj)
                if idxs:
                    records.append(
                        {
                            "element": object_name(obj),
                            "class": cls or type(obj).__name__,
                            **idxs,
                        }
                    )
        except Exception:
            pass

    for warn_attr in ("Warnings", "GetWarnings"):
        w = getattr(cmd, warn_attr, None)
        if callable(w):
            try:
                warnings = w() or []
                violations.extend(str(x) for x in warnings)
            except Exception:
                pass
    violations.extend(pf_messages[-10:])

    all_zero = _indices_all_zero(records)
    configured = bool(model_probe.get("model_seems_configured"))

    result["records"] = records
    result["violations"] = violations
    result["model_probe"] = model_probe
    result["pf_messages"] = pf_messages[-15:]

    if not records:
        result["ok"] = False
        result["status"] = StudyStatus.PARTIAL.value
        result["warning"] = (
            "ComRel ejecutado pero no hay atributos SAIDI/SAIFI/ASAI/ENS legibles "
            "en barras, cargas, gens ni ComRel."
        )
        result["message"] = result["warning"]
        result["summary"] = {
            "n_records": 0,
            "n_violations": len(violations),
            "data_complete": False,
            "indices_all_zero": True,
            "model_seems_configured": configured,
            "note": (
                "Faltan datos de falla/reparación o el estudio ComRel no está "
                "configurado (load points, failure models)."
                if not configured
                else "Hay indicios de datos Rel* pero los índices no se exportaron "
                "con los nombres esperados — revisar mapeo en GUI."
            ),
        }
    elif all_zero:
        result["ok"] = False
        result["status"] = StudyStatus.PARTIAL.value
        result["warning"] = (
            "ComRel produjo registros pero SAIDI/SAIFI/ASAI/ENS son todos 0. "
            + (
                "El modelo no parece tener tasas de falla/MTTR configuradas."
                if not configured
                else "Verificar load points, modos de falla y horizonte ComRel."
            )
        )
        result["message"] = result["warning"]
        result["summary"] = {
            "n_records": len(records),
            "n_violations": len(violations),
            "data_complete": False,
            "indices_all_zero": True,
            "model_seems_configured": configured,
            "note": result["warning"],
        }
    else:
        result["ok"] = True
        result["status"] = StudyStatus.SUCCESS.value
        result["summary"] = {
            "n_records": len(records),
            "n_violations": len(violations),
            "data_complete": True,
            "indices_all_zero": False,
            "model_seems_configured": configured,
            "note": "Índices no nulos leídos tras ComRel.",
        }

    # Composiciones N-1/N-2 + enumeración de estados Billinton/Allan
    try:
        from flujos.studies.reliability_compositions import run_all as _run_compositions

        extra = _run_compositions(bridge)
    except Exception as exc:
        extra = {
            "compositions": {"ok": False, "error": str(exc), "records": []},
            "state_enumeration": {"ok": False, "error": str(exc), "records": []},
        }

    compositions = extra.get("compositions") or {}
    states = extra.get("state_enumeration") or {}
    result["compositions"] = compositions
    result["state_enumeration"] = states

    for rec in compositions.get("records") or []:
        if isinstance(rec, dict):
            records.append(rec)
    for rec in (states.get("records") or [])[:50]:
        if isinstance(rec, dict):
            records.append(rec)
    result["records"] = records

    # Violaciones desde composiciones críticas
    for crit in compositions.get("top_critical") or []:
        elems = ",".join(crit.get("elements") or [])
        violations.append(
            f"composición N-{crit.get('order')}: {elems} "
            f"(viol={crit.get('n_violations')}, sev={crit.get('severity')})"
        )
    result["violations"] = violations

    summary = dict(result.get("summary") or {})
    summary.update(
        {
            "n_records": len(records),
            "n_violations": len(violations),
            "n_compositions": compositions.get("n_compositions", 0),
            "n_critical_compositions": compositions.get("n_critical", 0),
            "state_ens_mwh": states.get("ens_mwh"),
            "state_saifi": states.get("saifi"),
            "state_saidi_h": states.get("saidi_h"),
            "state_status": states.get("status"),
        }
    )
    result["summary"] = summary
    auxiliary_ok = _optional_block_complete(compositions) and _optional_block_complete(states)
    if result["status"] == StudyStatus.SUCCESS.value and not auxiliary_ok:
        result["status"] = StudyStatus.PARTIAL.value
        result["ok"] = False
        result.setdefault("warnings", []).append(
            "ComRel produjo índices, pero las composiciones/estados no terminaron por completo."
        )
    native_records = [
        record
        for record in records
        if isinstance(record, dict)
        and any(key in record for key in _INDEX_VARIANTS)
    ]
    complete = result["status"] == StudyStatus.SUCCESS.value
    result["command_used"] = _command_name(cmd)
    result["calculation_method"] = "powerfactory_comrel_plus_nk_state_enumeration"
    result["validation_level"] = (
        "native_indices_and_compositions" if complete else "partial_reliability_evidence"
    )
    result["coverage"] = {
        "records_total": len(records),
        "records_with_indices": len(native_records),
        "compositions_completed": bool(compositions.get("ok", False)),
        "state_enumeration_completed": bool(states.get("ok", False)),
        "ratio": 1.0 if complete else 0.5 if records else 0.0,
    }
    result["data_quality"] = {
        "complete": complete,
        "records_total": len(records),
        "records_valid": len(native_records),
        "records_missing": max(0, len(bridge.cache.loads) - len(native_records)),
    }
    return result
