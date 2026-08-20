"""Estabilidad de tensión: punto de colapso, margen y cantidad permisible.

Referencias (régimen permanente / curvas PV-QV):
- Kundur, P. Power System Stability and Control. McGraw-Hill.
- Taylor, C. W. Power System Voltage Stability. McGraw-Hill.
- Límites post-contingencia: COES PR-08 / IEEE vía flujos.norms.
- Revisiones post-Kundur/Taylor: docs/bibliography.md #73-76.

`run_pv_collapse` validado (tests/unit/test_voltage_stability_pv.py) contra
el punto de "nariz" analítico de un sistema radial de 2 barras sin pérdidas
(cuadrática V2² derivada de las mismas ecuaciones de flujo de potencia AC
validadas en decision_layer/gnn — power_flow_residual/ybus_from_lines): el
lambda de colapso detectado por el barrido coincide con el lambda analítico
dentro de ~1.5 pasos de d_lambda.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flujos import config as app_config
from flujos.studies._helpers import object_name, pf_attr, quick_ldf, safe_attr
from flujos.studies._helpers import system_load_mw as _system_load_mw

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge


def _vs_cfg() -> dict[str, Any]:
    defaults = {
        "enabled": True,
        "d_lambda": 0.05,
        "max_lambda": 3.0,
        "u_collapse_pu": 0.70,
        "safety_factor": 0.80,
        "qv_buses_top_n": 10,
    }
    sec = app_config.study_section("stability")
    raw = sec.get("voltage_stability") if isinstance(sec.get("voltage_stability"), dict) else {}
    defaults.update(raw or {})
    return defaults


_quick_ldf = quick_ldf


def _bus_voltages(bridge: PowerFactoryBridge) -> list[tuple[str, float, Any]]:
    out: list[tuple[str, float, Any]] = []
    for bus in list(bridge.cache.buses or []):
        u = pf_attr(bus, "m:u", "m:Ul")
        if isinstance(u, (int, float)):
            out.append((object_name(bus), float(u), bus))
    return out


def _load_scales(bridge: PowerFactoryBridge) -> list[tuple[Any, float]]:
    """Guarda scale actual de cada carga (atributo scale / scale0 / dP)."""
    saved: list[tuple[Any, float]] = []
    for load in list(bridge.cache.loads or []):
        sc = safe_attr(load, "scale")
        if sc is None:
            sc = safe_attr(load, "scale0")
        if sc is None:
            sc = 1.0
        try:
            saved.append((load, float(sc)))
        except (TypeError, ValueError):
            saved.append((load, 1.0))
    return saved


def _apply_load_factor(saved: list[tuple[Any, float]], factor: float) -> None:
    for load, base in saved:
        try:
            if hasattr(load, "scale"):
                load.scale = base * factor
            elif hasattr(load, "scale0"):
                load.scale0 = base * factor
            else:
                # Fallback: escalar plini / qlini
                p = safe_attr(load, "plini")
                q = safe_attr(load, "qlini")
                if isinstance(p, (int, float)):
                    if not hasattr(load, "_flujos_plini0"):
                        setattr(load, "_flujos_plini0", float(p))
                    load.plini = getattr(load, "_flujos_plini0") * factor
                if isinstance(q, (int, float)):
                    if not hasattr(load, "_flujos_qlini0"):
                        setattr(load, "_flujos_qlini0", float(q))
                    load.qlini = getattr(load, "_flujos_qlini0") * factor
        except Exception:
            pass


def _restore_loads(saved: list[tuple[Any, float]]) -> None:
    for load, base in saved:
        try:
            if hasattr(load, "scale"):
                load.scale = base
            elif hasattr(load, "scale0"):
                load.scale0 = base
            if hasattr(load, "_flujos_plini0"):
                load.plini = getattr(load, "_flujos_plini0")
                delattr(load, "_flujos_plini0")
            if hasattr(load, "_flujos_qlini0"):
                load.qlini = getattr(load, "_flujos_qlini0")
                delattr(load, "_flujos_qlini0")
        except Exception:
            pass


def run_pv_collapse(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """
    Barrido PV (carga × λ) hasta no-convergencia o U_min < u_collapse.

    Retorna p_collapse, márgenes y cantidad permisible.
    """
    cfg = _vs_cfg()
    if not cfg.get("enabled", True):
        return {"ok": True, "enabled": False}

    d_lam = float(cfg.get("d_lambda", 0.05))
    max_lam = float(cfg.get("max_lambda", 3.0))
    u_col = float(cfg.get("u_collapse_pu", 0.70))
    safety = float(cfg.get("safety_factor", 0.80))

    saved = _load_scales(bridge)
    if not saved:
        return {
            "ok": True,
            "enabled": True,
            "status": "missing_data",
            "note": "No hay cargas ElmLod para barrido PV.",
        }

    # Punto base
    _apply_load_factor(saved, 1.0)
    if not _quick_ldf(bridge):
        _restore_loads(saved)
        return {
            "ok": False,
            "enabled": True,
            "status": "base_ldf_failed",
            "note": "LDF base no convergió; no se puede barrer PV.",
        }

    p_base = _system_load_mw(bridge)
    buses0 = _bus_voltages(bridge)
    u_min_base = min((u for _, u, _ in buses0), default=None)

    curve: list[dict[str, Any]] = [
        {"lambda": 1.0, "p_mw": p_base, "u_min": u_min_base, "converged": True}
    ]

    last_ok_lam = 1.0
    last_ok_p = p_base
    last_ok_u = u_min_base
    collapse_lam = None
    collapse_reason = None

    lam = 1.0 + d_lam
    while lam <= max_lam + 1e-9:
        _apply_load_factor(saved, lam)
        ok = _quick_ldf(bridge)
        if not ok:
            collapse_lam = lam
            collapse_reason = "ldf_divergence"
            curve.append({"lambda": lam, "p_mw": None, "u_min": None, "converged": False})
            break
        p_now = _system_load_mw(bridge)
        buses = _bus_voltages(bridge)
        u_min = min((u for _, u, _ in buses), default=None)
        curve.append({"lambda": lam, "p_mw": p_now, "u_min": u_min, "converged": True})
        if u_min is not None and u_min < u_col:
            collapse_lam = lam
            collapse_reason = "u_below_collapse_threshold"
            break
        last_ok_lam = lam
        last_ok_p = p_now
        last_ok_u = u_min
        lam += d_lam

    _restore_loads(saved)
    _quick_ldf(bridge)

    if collapse_lam is None:
        # No se alcanzó colapso: usar último punto como cota inferior del colapso
        p_collapse = last_ok_p
        collapse_lam = last_ok_lam
        collapse_reason = "max_lambda_reached_no_collapse"
        interpolated = False
    else:
        # Interpolación lineal entre último OK y fallo (Kundur/Taylor nose approx)
        if last_ok_p and collapse_reason == "ldf_divergence":
            p_collapse = last_ok_p  # último convergente ≈ nose
            interpolated = True
        elif last_ok_u is not None and collapse_reason == "u_below_collapse_threshold":
            # Interpolar λ donde U = u_col
            u_prev = last_ok_u
            # u en el punto de colapso está en curve[-1]
            u_fail = curve[-1].get("u_min")
            if isinstance(u_fail, (int, float)) and abs(u_fail - u_prev) > 1e-9:
                frac = (u_col - u_prev) / (u_fail - u_prev)
                frac = max(0.0, min(1.0, frac))
                p_fail = curve[-1].get("p_mw") or last_ok_p
                p_collapse = last_ok_p + frac * (float(p_fail) - last_ok_p)
            else:
                p_collapse = last_ok_p
            interpolated = True
        else:
            p_collapse = last_ok_p
            interpolated = False

    margin_mw = max(0.0, float(p_collapse) - float(p_base)) if p_base else 0.0
    margin_pu = (margin_mw / p_base) if p_base and p_base > 1e-9 else 0.0
    permissible = float(p_base) + safety * margin_mw

    # Barras críticas (menor U en base)
    critical_buses = sorted(buses0, key=lambda t: t[1])[: int(cfg.get("qv_buses_top_n", 10))]

    return {
        "ok": True,
        "enabled": True,
        "status": "ok",
        "method": "pv_load_scaling",
        "references": [
            "Kundur, P. Power System Stability and Control",
            "Taylor, C. W. Power System Voltage Stability",
        ],
        "p_base_mw": p_base,
        "p_collapse_mw": float(p_collapse),
        "collapse_lambda": float(collapse_lam),
        "collapse_reason": collapse_reason,
        "collapse_margin_mw": margin_mw,
        "collapse_margin_pu": margin_pu,
        "permissible_load_mw": permissible,
        "safety_factor": safety,
        "u_collapse_pu": u_col,
        "u_min_base": u_min_base,
        "u_min_last_ok": last_ok_u,
        "interpolated": interpolated,
        "pv_curve": curve,
        "critical_buses": [
            {"bus": name, "u_pu": u} for name, u, _ in critical_buses
        ],
        "note": (
            "Cantidad permisible = P_base + safety_factor × (P_collapse − P_base). "
            "Verificar banda N-1 COES en stability.run."
        ),
    }


def run_qv_sample(bridge: PowerFactoryBridge, buses_top_n: int = 10) -> dict[str, Any]:
    """
    Estimación QV simplificada: en barras críticas, reportar Q de cargas/shunts
    y margen reactivo relativo (proxy si no hay ComVstab).
    """
    if not _quick_ldf(bridge):
        return {"ok": False, "records": [], "note": "LDF requerido para QV sample"}

    buses = _bus_voltages(bridge)
    critical = sorted(buses, key=lambda t: t[1])[:buses_top_n]
    records: list[dict[str, Any]] = []
    for name, u, bus in critical:
        q = pf_attr(bus, "m:Qsum", "c:Qsum", "m:Q")
        records.append(
            {
                "type": "qv_sample",
                "bus": name,
                "u_pu": u,
                "q_mvar": float(q) if isinstance(q, (int, float)) else None,
                # Proxy: distancia a u_collapse como margen de tensión
                "voltage_margin_to_collapse_pu": max(0.0, u - 0.70),
            }
        )
    q_collapse_proxy = sum(
        abs(r["q_mvar"]) for r in records if isinstance(r.get("q_mvar"), (int, float))
    )
    return {
        "ok": True,
        "q_collapse_mvar_proxy": q_collapse_proxy,
        "records": records,
        "note": "QV proxy en barras críticas; ComVstab formal pendiente si la licencia lo permite.",
    }


def run_voltage_stability(bridge: PowerFactoryBridge) -> dict[str, Any]:
    cfg = _vs_cfg()
    pv = run_pv_collapse(bridge)
    qv = run_qv_sample(bridge, int(cfg.get("qv_buses_top_n", 10)))
    return {
        "pv": pv,
        "qv": qv,
        "p_collapse_mw": pv.get("p_collapse_mw"),
        "collapse_margin_mw": pv.get("collapse_margin_mw"),
        "collapse_margin_pu": pv.get("collapse_margin_pu"),
        "permissible_load_mw": pv.get("permissible_load_mw"),
        "q_collapse_mvar": qv.get("q_collapse_mvar_proxy"),
    }
