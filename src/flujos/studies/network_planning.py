"""Optimización para planificación de redes (refuerzo / OPF / ubicación)."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from flujos.contracts import StudyStatus
from flujos.studies._helpers import base_result, object_name, safe_attr

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge

_OPT_COMMANDS = (
    "ComOpf",
    "ComOptnet",
    "ComOptim",
    "ComNetreinforcement",
    "ComTransfercap",
)


def list_available_optimization_commands(bridge: PowerFactoryBridge) -> list[str]:
    available: list[str] = []
    sc = bridge.app.GetActiveStudyCase()
    if sc is not None:
        try:
            for obj in sc.GetContents("*.Com*", 1) or []:
                cls = obj.GetClassName()
                if cls in _OPT_COMMANDS and hasattr(obj, "Execute"):
                    if cls not in available:
                        available.append(cls)
        except Exception:
            pass
    return [c for c in _OPT_COMMANDS if c in available]


def _collect_reinforcement_candidates(bridge: PowerFactoryBridge) -> tuple[list[dict], list[str]]:
    from flujos.norms import check_loading, load_norms

    norms = load_norms()
    screen = norms.planning_screen_threshold
    records: list[dict[str, Any]] = []
    violations: list[str] = []
    for line in bridge.cache.lines:
        loading = safe_attr(line, "m:loading")
        flagged = isinstance(loading, (int, float)) and loading > screen
        records.append(
            {
                "element": object_name(line),
                "class": "ElmLne",
                "loading_pct": loading,
                "candidate_reinforce": flagged,
                "norm_profile": norms.key,
                "screen_threshold_pct": screen,
            }
        )
        if isinstance(loading, (int, float)):
            chk = check_loading(float(loading), norms, element_class="ElmLne")
            if not chk["ok"]:
                violations.append(
                    f"línea sobrecargada [{norms.key}]: {object_name(line)} "
                    f"({loading}% > {chk['limit_pct']}%)"
                )

    for tr in bridge.cache.transformers:
        loading = safe_attr(tr, "m:loading")
        flagged = isinstance(loading, (int, float)) and loading > screen
        records.append(
            {
                "element": object_name(tr),
                "class": "ElmTr",
                "loading_pct": loading,
                "candidate_reinforce": flagged,
                "norm_profile": norms.key,
                "screen_threshold_pct": screen,
            }
        )
        if isinstance(loading, (int, float)):
            chk = check_loading(float(loading), norms, element_class="ElmTr")
            if not chk["ok"]:
                violations.append(
                    f"transformador sobrecargado [{norms.key}]: {object_name(tr)} "
                    f"({loading}% > {chk['limit_pct']}%)"
                )
    return records, violations


def run(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """
    Planificación de red:
    1) ComLdf + cribado de refuerzos por loading (siempre; reproducible y rápido).
    2) ComOpf solo si FLUJOS_RUN_OPF=1 (puede no converger / tardar mucho en SEIN).
    """
    available = list_available_optimization_commands(bridge)
    result = base_result("network_planning_optimization", bridge)

    try:
        # Reutilizar el LDF robusto (reintentos de modo/escenario/Vacios)
        from flujos.studies.load_flow import run as run_ldf

        ldf_result = run_ldf(bridge)
        if not ldf_result.get("ok", True):
            raise RuntimeError(ldf_result.get("message") or "ComLdf falló")
    except Exception as exc:
        result["ok"] = False
        result["status"] = StudyStatus.FAILED.value
        result["message"] = f"ComLdf previo a planificación falló: {exc}"
        result["summary"] = {"available_commands": available, "command_used": "ComLdf"}
        result["data_quality"] = {
            "complete": False,
            "records_total": 0,
            "records_valid": 0,
            "records_missing": 1,
        }
        return result

    # Refrescar caché tras LDF
    bridge.refresh_network_cache()
    records, violations = _collect_reinforcement_candidates(bridge)

    opf_msg = ""
    opf_failed = False
    used = "ComLdf+reinforcement_screen"
    run_opf = os.getenv("FLUJOS_RUN_OPF", "").strip().lower() in {"1", "true", "yes"}
    if run_opf and "ComOpf" in available:
        try:
            cmd = bridge._get_command("ComOpf")
            bridge._execute(cmd, "ComOpf (optimización de planificación)")
            bridge.refresh_network_cache()
            records, violations = _collect_reinforcement_candidates(bridge)
            used = "ComOpf"
            opf_msg = " ComOpf ejecutado."
        except Exception as exc:
            opf_failed = True
            opf_msg = f" ComOpf no convergó/falló ({exc}); se mantienen candidatos post-LDF."

    n_cand = sum(1 for r in records if r.get("candidate_reinforce"))
    records_with_loading = sum(
        isinstance(record.get("loading_pct"), (int, float)) for record in records
    )
    if not records:
        status = StudyStatus.NOT_APPLICABLE
    elif records_with_loading < len(records) or opf_failed:
        status = StudyStatus.PARTIAL
    else:
        status = StudyStatus.SUCCESS
    result["ok"] = status is StudyStatus.SUCCESS
    result["status"] = status.value
    result["message"] = (
        f"Cribado de refuerzos post-LDF: {n_cand} candidatos (loading>80%).{opf_msg}"
    )
    result["records"] = records
    result["violations"] = violations
    result["summary"] = {
        "available_commands": available,
        "command_used": used,
        "n_records": len(records),
        "n_candidates": n_cand,
        "n_violations": len(violations),
        "opf_enabled": run_opf,
    }
    result["coverage"] = {
        "assets_total": len(records),
        "assets_with_loading": records_with_loading,
        "ratio": records_with_loading / len(records) if records else 0.0,
    }
    result["data_quality"] = {
        "complete": status is StudyStatus.SUCCESS,
        "records_total": len(records),
        "records_valid": records_with_loading,
        "records_missing": max(0, len(records) - records_with_loading),
    }
    return result


def run_integrated(*args: Any, **kwargs: Any) -> Any:
    """Entrada al orquestador nuevo; ``run`` conserva el cribado legado."""
    from flujos.planning.integrated import run_integrated_planning

    return run_integrated_planning(*args, **kwargs)
