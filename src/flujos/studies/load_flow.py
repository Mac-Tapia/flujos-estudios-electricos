"""Flujo de potencia (ComLdf) — convergencia obligatoria en todos los study cases."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flujos.studies._helpers import (
    base_result,
    collect_pf_messages,
    diagnose_ldf_failure,
    extract_year,
    object_name,
    pf_attr,
)

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge


def _study_year(bridge: PowerFactoryBridge) -> str | None:
    sc = bridge.app.GetActiveStudyCase()
    if sc is None:
        return None
    # Preferir SetTime.year
    try:
        for st in sc.GetContents("*.SetTime") or []:
            year = getattr(st, "year", None)
            if year:
                return str(int(year))
    except Exception:
        pass
    return extract_year(getattr(sc, "loc_name", "") or "")


def _count_bus_voltages(bridge: PowerFactoryBridge) -> tuple[int, int]:
    buses = list(bridge.app.GetCalcRelevantObjects("ElmTerm") or [])
    n_u = 0
    for bus in buses:
        u = pf_attr(bus, "m:u", "m:Ul")
        if isinstance(u, (int, float)):
            n_u += 1
    return n_u, len(buses)


def _apply_opts(cmd: Any, opts: dict[str, Any]) -> None:
    for attr, value in opts.items():
        if hasattr(cmd, attr):
            try:
                setattr(cmd, attr, value)
            except Exception:
                pass


def _try_ldf_modes(bridge: PowerFactoryBridge, cmd: Any) -> dict[str, Any]:
    """
    Prueba modos de red y arranques seguros hasta converger con tensiones válidas.

    Orden: iopt_net original → 0 (AC bal.) → 2 (AC desbal.) → 1 (DC).
    Si ninguno converge, reintenta con límites Q relajados y flat-start.
    """
    original = getattr(cmd, "iopt_net", 0)
    modes: list[int] = []
    for m in (original, 0, 2, 1):
        if m not in modes:
            modes.append(m)

    base_opts = {"iopt_lim": 0, "iopt_lev": 1, "iopt_pq": 0, "iopt_tem": 0}
    profiles: list[tuple[str, dict[str, Any]]] = [
        ("default", {}),
        ("relaxed_q", {"iopt_lim": 0, "iopt_pq": 0}),
        ("flat_start", {"iopt_lim": 0, "iopt_pq": 0, "i_start": 0, "iopt_init": 0}),
    ]

    attempts: list[dict[str, Any]] = []
    pf_msgs: list[str] = []

    def _run(mode: int, profile_name: str, extra: dict[str, Any]) -> dict[str, Any] | None:
        nonlocal pf_msgs
        opts = {**base_opts, "iopt_net": mode, **extra}
        _apply_opts(cmd, opts)
        err = cmd.Execute()
        n_u, n_buses = _count_bus_voltages(bridge)
        msgs = collect_pf_messages(bridge.app, limit=20)
        if msgs:
            pf_msgs = msgs
        attempts.append(
            {
                "iopt_net": mode,
                "profile": profile_name,
                "execute_code": err,
                "buses_with_u": n_u,
                "n_buses": n_buses,
                "pf_messages_tail": msgs[-5:] if msgs else [],
            }
        )
        if err == 0 and n_u > 0:
            return {
                "ok": True,
                "iopt_net": mode,
                "profile": profile_name,
                "execute_code": err,
                "buses_with_u": n_u,
                "n_buses": n_buses,
                "attempts": attempts,
                "pf_messages": pf_msgs[-15:],
            }
        return None

    # Pasada rápida: todos los modos con perfil default
    for mode in modes:
        hit = _run(mode, "default", {})
        if hit:
            return hit

    # Solo si falló todo: perfiles más permisivos
    for profile_name, extra in profiles[1:]:
        for mode in modes:
            hit = _run(mode, profile_name, extra)
            if hit:
                return hit

    last = attempts[-1] if attempts else {}
    return {
        "ok": False,
        "iopt_net": None,
        "profile": None,
        "execute_code": last.get("execute_code"),
        "buses_with_u": last.get("buses_with_u", 0),
        "n_buses": last.get("n_buses", 0),
        "attempts": attempts,
        "pf_messages": pf_msgs[-15:],
    }


def _activate_obj(obj: Any) -> bool:
    if obj is None or not hasattr(obj, "Activate"):
        return False
    try:
        obj.Activate()
        return True
    except Exception:
        return False


def _deactivate_obj(obj: Any) -> bool:
    if obj is None or not hasattr(obj, "Deactivate"):
        return False
    try:
        obj.Deactivate()
        return True
    except Exception:
        return False


def _operation_scenarios_for_year(bridge: PowerFactoryBridge, year: str) -> list[Any]:
    folder = bridge.app.GetProjectFolder("scen")
    if folder is None:
        return []
    try:
        ops = list(folder.GetContents("*.IntScenario", 1) or [])
    except Exception:
        return []
    # Preferir escenarios de demanda típicos de planificación
    preferred_suffixes = (
        f"{year}_AvMax",
        f"{year}_EsMin",
        f"{year}_EsMed",
        f"{year}_EsMax",
        f"{year}_AvMed",
        f"{year}_AvMin",
        year,
        f"{year}_S0",
    )
    by_name = {o.loc_name: o for o in ops}
    ordered: list[Any] = []
    for name in preferred_suffixes:
        if name in by_name:
            ordered.append(by_name[name])
    # Otros que contengan el año
    for o in ops:
        if year in o.loc_name and o not in ordered:
            ordered.append(o)
    return ordered


def _vacios_stages_for_year(bridge: PowerFactoryBridge, year: str) -> list[Any]:
    """Etapas SPL/Vacios del año — necesarias en largo plazo (p. ej. 2030)."""
    folder = bridge.app.GetProjectFolder("scheme")
    if folder is None:
        return []
    try:
        stages = list(folder.GetContents("*.IntSstage", 1) or [])
    except Exception:
        return []
    matched = [
        s
        for s in stages
        if "Vacios" in s.GetFullName() and year in s.GetFullName()
    ]
    # Estiaje antes que Avenida (coincide con casos DIAGNOSTICO)
    def _key(s: Any) -> tuple:
        full = s.GetFullName()
        return (0 if "Estiaje" in full else 1, full)

    return sorted(matched, key=_key)


def _prepare_linked(bridge: PowerFactoryBridge) -> dict[str, Any]:
    info: dict[str, Any] = {}
    sc = bridge.app.GetActiveStudyCase()
    if sc is None:
        return info
    scen = getattr(sc, "cpScenario", None)
    if scen is not None:
        info["scenario"] = getattr(scen, "loc_name", None)
        _activate_obj(scen)
    # No forzar Activation de pRecSstage aquí: puede dejar stages ITC incorrectos.
    # Se aplican Vacios solo si el LDF falla.
    return info


def run(bridge: PowerFactoryBridge) -> dict[str, Any]:
    from flujos.bridge.powerfactory_bridge import PowerFactoryError

    year = _study_year(bridge)
    prep = _prepare_linked(bridge)
    prep["year"] = year
    cmd = bridge._get_command("ComLdf")

    trail: list[dict[str, Any]] = []
    best = _try_ldf_modes(bridge, cmd)
    trail.append({"step": "linked_scenario", "result": best, "prep": dict(prep)})

    if not best["ok"] and year:
        # 1) Vacios del año + escenario vinculado
        for stage in _vacios_stages_for_year(bridge, year):
            parent = stage.GetParent() if hasattr(stage, "GetParent") else None
            # Quitar stage actual si apunta a otra variación
            sc = bridge.app.GetActiveStudyCase()
            cur = getattr(sc, "pRecSstage", None) if sc else None
            if cur is not None and cur != stage:
                cur_parent = cur.GetParent() if hasattr(cur, "GetParent") else None
                _deactivate_obj(cur_parent)

            _activate_obj(parent)
            _activate_obj(stage)
            # reactivar escenario operativo
            if sc is not None and getattr(sc, "cpScenario", None) is not None:
                _activate_obj(sc.cpScenario)

            best = _try_ldf_modes(bridge, cmd)
            trail.append(
                {
                    "step": "vacios_stage",
                    "stage": stage.GetFullName(),
                    "result": best,
                }
            )
            if best["ok"]:
                prep["stage"] = stage.GetFullName()
                prep["scheme"] = getattr(parent, "loc_name", None) if parent else None
                break

    if not best["ok"] and year:
        # 2) Probar otros Operation Scenarios del año + Vacios Estiaje
        stages = _vacios_stages_for_year(bridge, year)
        stage = stages[0] if stages else None
        parent = stage.GetParent() if stage is not None else None
        for scen in _operation_scenarios_for_year(bridge, year):
            _activate_obj(scen)
            if parent is not None:
                _activate_obj(parent)
            if stage is not None:
                _activate_obj(stage)
            best = _try_ldf_modes(bridge, cmd)
            trail.append(
                {
                    "step": "alt_operation_scenario",
                    "scenario": scen.loc_name,
                    "result": best,
                }
            )
            if best["ok"]:
                prep["scenario"] = scen.loc_name
                prep["stage"] = stage.GetFullName() if stage else None
                break

    if not best["ok"]:
        diagnosis = diagnose_ldf_failure(
            execute_code=best.get("execute_code"),
            buses_with_u=int(best.get("buses_with_u") or 0),
            n_buses=int(best.get("n_buses") or 0),
            year=year,
            pf_messages=list(best.get("pf_messages") or []),
            attempts=list(best.get("attempts") or []),
        )
        causes = "; ".join(diagnosis.get("likely_causes") or []) or "causa no determinada"
        raise PowerFactoryError(
            "ComLdf (flujo de potencia) no convergió tras reintentos "
            f"(year={year}, code={best.get('execute_code')}, "
            f"U={best.get('buses_with_u')}/{best.get('n_buses')}, "
            f"trail_steps={len(trail)}). Diagnóstico: {causes} "
            f"| pf_messages={diagnosis.get('pf_messages')!r} "
            f"| detail={diagnosis!r}"
        )

    bridge.refresh_network_cache()
    result = base_result(
        "load_flow",
        bridge,
        message=(
            f"ComLdf OK (iopt_net={best['iopt_net']}, "
            f"profile={best.get('profile')}, "
            f"U en {best['buses_with_u']}/{best['n_buses']} barras"
            + (f", scen={prep.get('scenario')}" if prep.get("scenario") else "")
            + ")"
        ),
    )
    result["prep"] = prep
    result["solver"] = {"best": best, "trail": trail}

    cache = bridge.cache
    violations: list[str] = []
    records: list[dict[str, Any]] = []

    from flujos.norms import check_loading, check_voltage, load_norms

    norms = load_norms()
    zero_voltage = 0
    missing_in_service_voltage = 0
    for bus in cache.buses:
        u = pf_attr(bus, "m:u", "m:Ul")
        out_of_service = bool(pf_attr(bus, "outserv", default=0))
        valid_voltage = isinstance(u, (int, float)) and float(u) > 0.0
        if out_of_service:
            value_status = "not_applicable"
        elif valid_voltage:
            value_status = "valid"
        else:
            value_status = "missing"
            missing_in_service_voltage += 1
        records.append(
            {
                "element": object_name(bus),
                "class": "ElmTerm",
                "u_pu": u,
                "phi_deg": pf_attr(bus, "m:phiu"),
                "out_of_service": out_of_service,
                "value_status": value_status,
            }
        )
        if isinstance(u, (int, float)) and u == 0.0:
            zero_voltage += 1
        if isinstance(u, (int, float)) and u != 0.0:
            chk = check_voltage(float(u), norms, contingency=False)
            if not chk["ok"]:
                violations.append(
                    f"tensión fuera de norma [{norms.key}] en {object_name(bus)}: "
                    f"{u} pu (banda {chk['min']}-{chk['max']})"
                )

    for line in cache.lines:
        loading = pf_attr(line, "m:loading")
        records.append(
            {
                "element": object_name(line),
                "class": "ElmLne",
                "loading_pct": loading,
                "p_mw": pf_attr(line, "m:P:bus1"),
                "q_mvar": pf_attr(line, "m:Q:bus1"),
            }
        )
        if isinstance(loading, (int, float)):
            chk = check_loading(float(loading), norms, element_class="ElmLne")
            if not chk["ok"]:
                violations.append(
                    f"sobrecarga normativa [{norms.key}] línea {object_name(line)}: "
                    f"{loading}% > {chk['limit_pct']}%"
                )

    for tr in cache.transformers:
        loading = pf_attr(tr, "m:loading")
        records.append(
            {
                "element": object_name(tr),
                "class": "ElmTr",
                "loading_pct": loading,
            }
        )
        if isinstance(loading, (int, float)):
            chk = check_loading(float(loading), norms, element_class="ElmTr")
            if not chk["ok"]:
                violations.append(
                    f"sobrecarga normativa [{norms.key}] transformador {object_name(tr)}: "
                    f"{loading}% > {chk['limit_pct']}%"
                )

    # Snapshot de demanda (P/Q) — input de planificación sin estudio extra obligatorio
    from flujos.studies.demand import collect_load_records

    demand_records, demand_summary = collect_load_records(bridge)

    result["records"] = records
    result["demand_records"] = demand_records
    result["violations"] = violations
    result["summary"] = {
        "n_buses": len(cache.buses),
        "n_lines": len(cache.lines),
        "n_transformers": len(cache.transformers),
        "n_violations": len(violations),
        "buses_with_u": best["buses_with_u"],
        "buses_u_zero": zero_voltage,
        "iopt_net": best["iopt_net"],
        "profile": best.get("profile"),
        "converged": True,
        "demand": demand_summary,
        "norm_profile": norms.key,
        "norm_voltage_band": [norms.v_normal.min, norms.v_normal.max],
        "norm_loading_max_pct": norms.loading_normal_max,
        "warning": (
            f"{missing_in_service_voltage} barras en servicio sin tensión válida; "
            f"{zero_voltage} barras reportaron U=0 pu"
            if missing_in_service_voltage or zero_voltage
            else None
        ),
    }
    valid_records = sum(
        1 for record in records if record.get("value_status", "valid") == "valid"
    )
    result["data_quality"] = {
        "complete": missing_in_service_voltage == 0,
        "records_total": len(records),
        "records_valid": valid_records,
        "records_missing": missing_in_service_voltage,
        "note": "Los equipos fuera de servicio son no aplicables, no violaciones.",
    }
    if missing_in_service_voltage:
        result["status"] = "partial"
        result["ok"] = False
        result["warnings"] = [result["summary"]["warning"]]
    return result
