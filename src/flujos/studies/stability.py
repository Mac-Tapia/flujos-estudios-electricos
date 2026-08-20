"""Estabilidad (potencia, tensión y frecuencia) + márgenes de colapso PV/QV."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flujos import config as app_config
from flujos.contracts import StudyStatus
from flujos.norms import check_voltage, load_norms
from flujos.studies._helpers import base_result, object_name, pf_attr, safe_attr

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge


def _try_commands(bridge: PowerFactoryBridge, names: tuple[str, ...]) -> tuple[Any, str]:
    last: Exception | None = None
    for name in names:
        try:
            return bridge._get_command(name), name
        except Exception as exc:
            last = exc
    raise last or RuntimeError(f"Ningún comando disponible: {names}")


def _stability_cfg() -> dict[str, Any]:
    sec = app_config.study_section("stability")
    return {
        "rms_sim": bool(sec.get("rms_sim", True)),
        "voltage_stability": sec.get("voltage_stability")
        if isinstance(sec.get("voltage_stability"), dict)
        else {"enabled": True},
    }


def _set_status(result: dict[str, Any], status: StudyStatus) -> None:
    """Actualiza en conjunto los dos campos legados del contrato."""
    result["status"] = status.value
    result["ok"] = status is StudyStatus.SUCCESS


def _has_numeric_measurement(record: dict[str, Any]) -> bool:
    non_measurement_fields = {
        "element",
        "class",
        "type",
        "out_of_service",
        "out_of_step",
    }
    return any(
        key not in non_measurement_fields and isinstance(value, (int, float))
        for key, value in record.items()
    )


def run(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """
    Ejecuta estabilidad RMS (ComSim) y estudio de colapso de tensión (PV/QV).

    Violaciones de U/f usan normas COES/IEEE (contingency=True), no banda fija 0.9–1.1.
    """
    cfg = _stability_cfg()
    result = base_result("stability", bridge, message="")
    records: list[dict[str, Any]] = []
    violations: list[str] = []
    warnings: list[str] = []
    used = None
    rms_initialized = False
    norms = load_norms()
    rms_requested = bool(cfg.get("rms_sim", True))
    vs_cfg = cfg.get("voltage_stability") or {}
    voltage_stability_requested = bool(vs_cfg.get("enabled", True))
    block_status: dict[str, str] = {
        "rms": StudyStatus.NOT_APPLICABLE.value,
        "voltage_stability": StudyStatus.NOT_APPLICABLE.value,
    }

    if rms_requested:
        try:
            cmd, sim_command = _try_commands(bridge, ("ComSim", "ComSimoutage"))
        except Exception as exc:
            result["message"] = f"RMS no disponible: {exc}"
            warnings.append(result["message"])
            block_status["rms"] = StudyStatus.NOT_AVAILABLE.value
        else:
            try:
                init_cmd = bridge._get_command("ComInc")
                bridge._execute(init_cmd, "ComInc (inicialización RMS)")
                rms_initialized = True
            except Exception as exc:
                warnings.append(
                    f"ComInc no se pudo ejecutar antes de {sim_command}: {exc}. "
                    "El resultado RMS, si existe, será parcial."
                )
            try:
                bridge._execute(cmd, f"{sim_command} (estabilidad)")
                used = f"ComInc+{sim_command}" if rms_initialized else sim_command
                result["message"] = f"{used} ejecutado"
            except Exception as exc:
                result["message"] = f"RMS falló durante {sim_command}: {exc}"
                warnings.append(result["message"])
                block_status["rms"] = StudyStatus.FAILED.value

        if used:
            rms_records_before = len(records)
            for gen in bridge.cache.generators:
                records.append(
                    {
                        "element": object_name(gen),
                        "class": "ElmGen",
                        "p_mw": safe_attr(gen, "m:P:bus1"),
                        "q_mvar": safe_attr(gen, "m:Q:bus1"),
                        "speed": pf_attr(gen, "s:speed", "m:n"),
                        "out_of_step": safe_attr(gen, "s:outserv"),
                    }
                )

            for bus in bridge.cache.buses:
                u = safe_attr(bus, "m:u")
                f = pf_attr(bus, "m:fe", "m:f")
                if u is not None or f is not None:
                    rec: dict[str, Any] = {
                        "element": object_name(bus),
                        "class": "ElmTerm",
                        "u_pu": u,
                        "f_hz": f,
                    }
                    records.append(rec)
                    if isinstance(u, (int, float)):
                        chk = check_voltage(float(u), norms, contingency=True)
                        if not chk["ok"]:
                            violations.append(
                                f"tensión post-evento fuera de banda NORM[{norms.key}]: "
                                f"{object_name(bus)}={u} [{chk['min']},{chk['max']}]"
                            )
                    if isinstance(f, (int, float)):
                        if f < norms.freq_min or f > norms.freq_max:
                            violations.append(
                                f"frecuencia fuera de banda NORM[{norms.key}]: "
                                f"{object_name(bus)}={f} Hz "
                                f"[{norms.freq_min},{norms.freq_max}]"
                            )
            has_measurements = any(
                _has_numeric_measurement(r) for r in records[rms_records_before:]
            )
            block_status["rms"] = (
                StudyStatus.SUCCESS.value
                if has_measurements and rms_initialized
                else StudyStatus.PARTIAL.value
            )
            if block_status["rms"] == StudyStatus.PARTIAL.value:
                warnings.append(
                    f"{used} se ejecutó, pero falta inicialización reproducible o "
                    "resultados RMS observables."
                )

    # Estabilidad de tensión: colapso / margen / permisible
    vs_block: dict[str, Any] = {}
    if voltage_stability_requested:
        try:
            from flujos.studies.voltage_stability import run_voltage_stability

            vs_block = run_voltage_stability(bridge)
            pv = vs_block.get("pv") or {}
            qv = vs_block.get("qv") or {}
            pv_ok = (
                pv.get("ok") is True
                and pv.get("enabled", True) is not False
                and isinstance(pv.get("p_collapse_mw"), (int, float))
            )
            qv_ok = qv.get("ok") is True and bool(qv.get("records"))
            if pv_ok and qv_ok:
                block_status["voltage_stability"] = StudyStatus.SUCCESS.value
            elif pv_ok or qv_ok:
                block_status["voltage_stability"] = StudyStatus.PARTIAL.value
                warnings.append("El bloque PV/QV solo produjo resultados parciales.")
            else:
                block_status["voltage_stability"] = StudyStatus.FAILED.value
                warnings.append(
                    "El bloque PV/QV no produjo resultados válidos; revisar sus diagnósticos."
                )
            if pv.get("p_collapse_mw") is not None:
                records.append(
                    {
                        "element": "system",
                        "class": "voltage_stability",
                        "type": "collapse_metrics",
                        "p_base_mw": pv.get("p_base_mw"),
                        "p_collapse_mw": pv.get("p_collapse_mw"),
                        "collapse_margin_mw": pv.get("collapse_margin_mw"),
                        "collapse_margin_pu": pv.get("collapse_margin_pu"),
                        "permissible_load_mw": pv.get("permissible_load_mw"),
                        "q_collapse_mvar": vs_block.get("q_collapse_mvar"),
                    }
                )
            for qb in (vs_block.get("qv") or {}).get("records") or []:
                records.append(qb)
            # Margen muy bajo → violación de planificación
            margin_pu = pv.get("collapse_margin_pu")
            if isinstance(margin_pu, (int, float)) and margin_pu < 0.05:
                violations.append(
                    f"margen de colapso bajo: {margin_pu:.4f} pu "
                    f"(P_collapse={pv.get('p_collapse_mw')} MW, "
                    f"permisible={pv.get('permissible_load_mw')} MW)"
                )
        except Exception as exc:
            vs_block = {"ok": False, "error": str(exc)}
            block_status["voltage_stability"] = StudyStatus.FAILED.value
            warnings.append(f"Estabilidad de tensión falló: {exc}")

    requested = [
        block_status[name]
        for name, enabled in (
            ("rms", rms_requested),
            ("voltage_stability", voltage_stability_requested),
        )
        if enabled
    ]
    n_success = requested.count(StudyStatus.SUCCESS.value)
    n_partial = requested.count(StudyStatus.PARTIAL.value)
    if not requested:
        overall_status = StudyStatus.NOT_APPLICABLE
    elif n_success == len(requested):
        overall_status = StudyStatus.SUCCESS
    elif n_success or n_partial:
        overall_status = StudyStatus.PARTIAL
    elif (
        rms_requested
        and block_status["rms"] == StudyStatus.NOT_AVAILABLE.value
    ):
        # No convertir la ausencia de licencia/comando RMS en un éxito aparente.
        overall_status = StudyStatus.NOT_AVAILABLE
    else:
        overall_status = StudyStatus.FAILED
    _set_status(result, overall_status)

    completed_equivalent = n_success + 0.5 * n_partial
    coverage_ratio = completed_equivalent / len(requested) if requested else 0.0
    if used and block_status["voltage_stability"] in {
        StudyStatus.SUCCESS.value,
        StudyStatus.PARTIAL.value,
    }:
        validation_level = "hybrid_native_rms_and_voltage_screening"
    elif used:
        validation_level = "native_rms_snapshot_screening"
    elif block_status["voltage_stability"] in {
        StudyStatus.SUCCESS.value,
        StudyStatus.PARTIAL.value,
    }:
        validation_level = "pv_qv_screening_without_rms"
    else:
        validation_level = "unvalidated"

    methods: list[str] = []
    if used:
        methods.append("powerfactory_rms_command_snapshot")
    if voltage_stability_requested:
        methods.extend(("pv_load_scaling", "qv_proxy"))
    valid_records = sum(_has_numeric_measurement(record) for record in records)

    result["records"] = records
    result["violations"] = violations
    result["warnings"] = warnings
    result["voltage_stability"] = vs_block
    result["calculation_method"] = "+".join(methods) if methods else "none"
    result["command_used"] = used
    result["coverage"] = {
        "requested_blocks": len(requested),
        "completed_blocks": n_success,
        "partial_blocks": n_partial,
        "ratio": coverage_ratio,
        "blocks": block_status,
        "rms_initialized": rms_initialized,
    }
    result["input_assumptions"] = [
        "Los eventos, modelos dinámicos y criterios RMS están configurados en el Study Case.",
        "PV usa escalamiento uniforme de cargas y QV es un proxy mientras ComVstab no se use.",
        "Las magnitudes extraídas tras RMS son una fotografía final, no series temporales completas.",
    ]
    result["validation_level"] = validation_level
    result["data_quality"] = {
        "complete": overall_status is StudyStatus.SUCCESS,
        "records_total": len(records),
        "records_valid": valid_records,
        "records_missing": len(records) - valid_records,
    }
    result["summary"] = {
        "command_used": used,
        "n_records": len(records),
        "n_violations": len(violations),
        "axes": ["power", "voltage", "frequency", "voltage_collapse"],
        "norm_profile": norms.key,
        "p_collapse_mw": vs_block.get("p_collapse_mw"),
        "collapse_margin_mw": vs_block.get("collapse_margin_mw"),
        "collapse_margin_pu": vs_block.get("collapse_margin_pu"),
        "permissible_load_mw": vs_block.get("permissible_load_mw"),
        "q_collapse_mvar": vs_block.get("q_collapse_mvar"),
        "coverage": result["coverage"],
        "validation_level": validation_level,
    }
    return result
