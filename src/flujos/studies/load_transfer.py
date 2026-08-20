"""Transferencia de carga entre alimentadores (A ↔ B).

Objetivo operativo (típico DigSILENT distribución):
1. Condición ANILLO: cerrar el punto de enlace (NOP / tie) → topología mallada.
2. Seccionamiento: abrir el seccionador óptimo en el alimentador origen.
3. Condición RADIAL final: la transferencia queda en radial; reportar MW máximos
   transferibles y el punto de seccionamiento (y viceversa B→A).

Si la licencia expone ComTieopt / ComTransfercap / similares, se intentan primero;
el núcleo del estudio es el barrido switch + LDF + normas COES/IEEE.

Referencias (reconfiguración anillo/radial y seccionamiento óptimo):
docs/bibliography.md #81-84.

Nota de alcance (precisión, evitar sobre-ingeniería): #84 (SciELO Perú 2024)
resuelve reconfiguración de red completa con múltiples switches simultáneos
vía recocido simulado — un espacio combinatorio grande (2^n_switches) que sí
justifica una metaheurística. Este módulo resuelve un problema más acotado
(1 punto de enlace + 1 seccionador por transferencia A↔B), ya cubierto de
forma exhaustiva y barata (`_best_transfer_for_direction` evalúa ≤15
candidatos con LDF real, lineal, no combinatorio). Forzar recocido simulado
aquí no aportaría precisión ni robustez — sería complejidad sin necesidad.
Recocido simulado quedaría justificado solo si el alcance se extiende a
reconfiguración multi-switch de red completa (fuera del alcance actual).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from flujos import config as app_config
from flujos.contracts import StudyStatus
from flujos.norms import check_loading, check_voltage, load_norms
from flujos.studies._helpers import base_result, object_name, pf_attr, quick_ldf, safe_attr

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge

_NATIVE_COMMANDS = (
    "ComTieopt",
    "ComTieOpt",
    "ComTransfercap",
    "ComSwitchopt",
    "ComRestore",
)


def _cfg() -> dict[str, Any]:
    defaults = {
        "try_native_commands": True,
        "ring_check": True,
        "max_pairs": 20,
        "max_section_candidates": 15,
        "max_open_couplers": 40,
        "require_radial_final": True,
    }
    sec = app_config.study_section("load_transfer")
    defaults.update(sec or {})
    return defaults


_quick_ldf = quick_ldf


def _is_open(obj: Any) -> bool | None:
    """True si el acoplador/interruptor está abierto (fuera / off)."""
    for attr, open_when in (
        ("on_off", 0),
        ("i_on", 0),
        ("iStatus", 0),
        ("nstatus", 0),
        ("outserv", 1),
    ):
        v = safe_attr(obj, attr)
        if v is None:
            continue
        try:
            return int(v) == int(open_when)
        except (TypeError, ValueError):
            continue
    # Fallback: outserv
    out = safe_attr(obj, "outserv")
    if out is not None:
        try:
            return int(out) == 1
        except (TypeError, ValueError):
            pass
    return None


def _set_switch_state(obj: Any, *, closed: bool) -> list[tuple[Any, str, Any]]:
    """Cierra/abre interruptor; devuelve lista (obj, attr, prev) para restaurar."""
    restores: list[tuple[Any, str, Any]] = []
    # Preferir on_off / i_on; si no, outserv (1=fuera)
    for attr in ("on_off", "i_on", "iStatus", "nstatus"):
        if not hasattr(obj, attr):
            continue
        prev = safe_attr(obj, attr)
        try:
            setattr(obj, attr, 1 if closed else 0)
            restores.append((obj, attr, prev))
            return restores
        except Exception:
            continue
    if hasattr(obj, "outserv"):
        prev = safe_attr(obj, "outserv")
        try:
            obj.outserv = 0 if closed else 1
            restores.append((obj, "outserv", prev))
        except Exception:
            pass
    return restores


def _restore_states(restores: list[tuple[Any, str, Any]]) -> None:
    for obj, attr, prev in reversed(restores):
        try:
            if prev is None:
                continue
            setattr(obj, attr, prev)
        except Exception:
            pass


def _post_metrics(bridge: PowerFactoryBridge, *, contingency: bool = True) -> dict[str, Any]:
    norms = load_norms()
    violations: list[str] = []
    u_min = None
    loading_max = 0.0

    for bus in list(bridge.cache.buses or [])[:400]:
        u = pf_attr(bus, "m:u", "m:Ul")
        if not isinstance(u, (int, float)):
            continue
        uf = float(u)
        u_min = uf if u_min is None else min(u_min, uf)
        chk = check_voltage(uf, norms, contingency=contingency)
        if not chk["ok"]:
            violations.append(
                f"U {object_name(bus)}={uf:.4f} fuera [{chk['min']},{chk['max']}]"
            )

    for line in list(bridge.cache.lines or [])[:400]:
        ld = pf_attr(line, "c:loading", "m:loading", "loading")
        if isinstance(ld, (int, float)):
            loading_max = max(loading_max, float(ld))
            chk = check_loading(
                float(ld), norms, element_class="ElmLne", contingency=contingency
            )
            if not chk["ok"]:
                violations.append(
                    f"loading {object_name(line)}={ld:.1f}% > {chk['limit_pct']}%"
                )

    return {
        "converged": True,
        "u_min": u_min,
        "loading_max_pct": loading_max,
        "n_violations": len(violations),
        "violations": violations[:25],
        "ok_limits": len(violations) == 0,
    }


def _feeder_power_mw(feeder: Any) -> float | None:
    for name in (
        "c:Psum",
        "m:Psum",
        "c:P",
        "m:P",
        "Psum",
        "c:loading",
    ):
        v = pf_attr(feeder, name)
        if isinstance(v, (int, float)):
            return abs(float(v))
    return None


def _collect_feeders(bridge: PowerFactoryBridge) -> list[Any]:
    cache = bridge.cache
    feeders = list(getattr(cache, "feeders", None) or [])
    if feeders:
        return feeders
    try:
        return list(bridge.app.GetCalcRelevantObjects("ElmFeeder") or [])
    except Exception:
        return []


def _collect_couplers(bridge: PowerFactoryBridge) -> list[Any]:
    cache = bridge.cache
    coups = list(getattr(cache, "couplers", None) or [])
    if coups:
        return coups
    out: list[Any] = []
    for cls in ("ElmCoup", "StaSwitch", "ElmSwitch"):
        try:
            out.extend(list(bridge.app.GetCalcRelevantObjects(cls) or []))
        except Exception:
            pass
    return out


def _try_native(bridge: PowerFactoryBridge) -> dict[str, Any]:
    tried: list[str] = []
    executed: list[dict[str, Any]] = []
    for name in _NATIVE_COMMANDS:
        try:
            cmd = bridge._get_command(name)
        except Exception:
            continue
        tried.append(name)
        try:
            bridge._execute(cmd, f"{name} (transferencia)")
            executed.append({"command": name, "ok": True})
        except Exception as exc:
            executed.append({"command": name, "ok": False, "error": str(exc)})
    return {"tried": tried, "executed": executed}


def _open_tie_candidates(bridge: PowerFactoryBridge, limit: int) -> list[dict[str, Any]]:
    """NOP / puntos de enlace normalmente abiertos."""
    cands: list[dict[str, Any]] = []
    for obj in _collect_couplers(bridge):
        open_state = _is_open(obj)
        if open_state is not True:
            continue
        cls = "ElmCoup"
        try:
            cls = obj.GetClassName() or cls
        except Exception:
            pass
        cands.append({"obj": obj, "name": object_name(obj), "class": cls, "role": "tie_nop"})
        if len(cands) >= limit:
            break
    return cands


def _section_candidates(
    bridge: PowerFactoryBridge,
    *,
    exclude_names: set[str],
    limit: int,
) -> list[dict[str, Any]]:
    """Candidatos a seccionamiento: líneas/acopladores en servicio (cerrados)."""
    cands: list[dict[str, Any]] = []
    for obj in _collect_couplers(bridge):
        name = object_name(obj)
        if name in exclude_names:
            continue
        if _is_open(obj) is True:
            continue
        cands.append(
            {
                "obj": obj,
                "name": name,
                "class": "ElmCoup",
                "role": "sectionalizer",
            }
        )
        if len(cands) >= limit:
            return cands

    for line in list(bridge.cache.lines or []):
        name = object_name(line)
        if name in exclude_names:
            continue
        out = safe_attr(line, "outserv")
        if out is not None:
            try:
                if int(out) == 1:
                    continue
            except (TypeError, ValueError):
                pass
        cands.append(
            {
                "obj": line,
                "name": name,
                "class": "ElmLne",
                "role": "sectionalizer_line",
            }
        )
        if len(cands) >= limit:
            break
    return cands


def _feeder_pairs(feeders: list[Any], max_pairs: int) -> list[tuple[Any, Any]]:
    pairs: list[tuple[Any, Any]] = []
    n = len(feeders)
    for i in range(n):
        for j in range(i + 1, n):
            pairs.append((feeders[i], feeders[j]))
            if len(pairs) >= max_pairs:
                return pairs
    return pairs


def _evaluate_ring(
    bridge: PowerFactoryBridge,
    tie: dict[str, Any],
) -> dict[str, Any]:
    """Cierra el NOP y evalúa condiciones en anillo (mallado)."""
    restores = _set_switch_state(tie["obj"], closed=True)
    try:
        ok = _quick_ldf(bridge)
        if not ok:
            return {
                "topology": "ring",
                "tie": tie["name"],
                "converged": False,
                "ok_limits": False,
                "note": "LDF no convergió en anillo (cierre del NOP)",
            }
        metrics = _post_metrics(bridge, contingency=True)
        return {
            "topology": "ring",
            "tie": tie["name"],
            "converged": True,
            **metrics,
            "note": (
                "Condición ANILLO tras cerrar el punto de enlace. "
                "La transferencia operativa debe seccionar y volver a radial."
            ),
        }
    finally:
        _restore_states(restores)
        _quick_ldf(bridge)


def _evaluate_transfer(
    bridge: PowerFactoryBridge,
    *,
    tie: dict[str, Any],
    section: dict[str, Any],
    feeder_from: Any,
    feeder_to: Any,
    p_from_base: float | None,
    p_to_base: float | None,
) -> dict[str, Any]:
    """
    Secuencia transferencia:
      1) cerrar tie (anillo breve)
      2) abrir seccionador → radial final
      3) LDF + límites
    """
    restores: list[tuple[Any, str, Any]] = []
    try:
        restores.extend(_set_switch_state(tie["obj"], closed=True))
        # Abrir seccionador (línea vía outserv o acoplador)
        if section["class"] == "ElmLne":
            prev = safe_attr(section["obj"], "outserv", 0)
            try:
                section["obj"].outserv = 1
                restores.append((section["obj"], "outserv", prev))
            except Exception:
                pass
        else:
            restores.extend(_set_switch_state(section["obj"], closed=False))

        ok = _quick_ldf(bridge)
        if not ok:
            return {
                "topology": "radial_transfer",
                "converged": False,
                "ok_limits": False,
                "tie": tie["name"],
                "section_point": section["name"],
                "feeder_from": object_name(feeder_from) if feeder_from else None,
                "feeder_to": object_name(feeder_to) if feeder_to else None,
                "transferred_mw": None,
                "note": "LDF no convergió tras seccionamiento (transferencia)",
            }

        metrics = _post_metrics(bridge, contingency=True)
        p_from = _feeder_power_mw(feeder_from) if feeder_from is not None else None
        p_to = _feeder_power_mw(feeder_to) if feeder_to is not None else None

        transferred = None
        if p_from_base is not None and p_from is not None:
            transferred = max(0.0, float(p_from_base) - float(p_from))
        elif p_to_base is not None and p_to is not None:
            transferred = max(0.0, float(p_to) - float(p_to_base))

        return {
            "topology": "radial_transfer",
            "converged": True,
            "tie": tie["name"],
            "section_point": section["name"],
            "section_class": section["class"],
            "feeder_from": object_name(feeder_from) if feeder_from else None,
            "feeder_to": object_name(feeder_to) if feeder_to else None,
            "p_from_base_mw": p_from_base,
            "p_from_after_mw": p_from,
            "p_to_base_mw": p_to_base,
            "p_to_after_mw": p_to,
            "transferred_mw": transferred,
            **metrics,
            "note": (
                "Condición RADIAL tras transferencia automática "
                "(cerrar enlace → abrir seccionamiento)."
            ),
        }
    finally:
        _restore_states(restores)
        _quick_ldf(bridge)


def _best_transfer_for_direction(
    bridge: PowerFactoryBridge,
    *,
    tie: dict[str, Any],
    sections: list[dict[str, Any]],
    feeder_from: Any,
    feeder_to: Any,
) -> dict[str, Any]:
    p_from_base = _feeder_power_mw(feeder_from) if feeder_from else None
    p_to_base = _feeder_power_mw(feeder_to) if feeder_to else None

    best: dict[str, Any] | None = None
    trials: list[dict[str, Any]] = []

    for sec in sections:
        rec = _evaluate_transfer(
            bridge,
            tie=tie,
            section=sec,
            feeder_from=feeder_from,
            feeder_to=feeder_to,
            p_from_base=p_from_base,
            p_to_base=p_to_base,
        )
        trials.append(rec)
        if not rec.get("converged") or not rec.get("ok_limits"):
            continue
        tw = rec.get("transferred_mw")
        score = float(tw) if isinstance(tw, (int, float)) else 0.0
        # Preferir mayor MW transferido y menor loading
        rank = (score, -float(rec.get("loading_max_pct") or 0))
        if best is None:
            best = {**rec, "_rank": rank}
        else:
            if rank > best.get("_rank", (-1, 0)):
                best = {**rec, "_rank": rank}

    if best is None:
        # Ninguno válido: reportar el de mayor MW aunque viole (diagnóstico)
        valid_any = [t for t in trials if t.get("converged")]
        if valid_any:
            valid_any.sort(
                key=lambda r: float(r.get("transferred_mw") or -1), reverse=True
            )
            best = valid_any[0]
            best["feasible"] = False
        else:
            return {
                "feasible": False,
                "max_transfer_mw": 0.0,
                "section_point": None,
                "trials": len(trials),
                "note": "Ninguna secuencia de transferencia convergió",
            }
    else:
        best["feasible"] = bool(best.get("ok_limits"))

    best.pop("_rank", None)
    return {
        "feasible": best.get("feasible", False),
        "max_transfer_mw": best.get("transferred_mw"),
        "section_point": best.get("section_point"),
        "best": best,
        "n_trials": len(trials),
        "direction": f"{best.get('feeder_from')}→{best.get('feeder_to')}",
    }


def run(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """
    Estudio de transferencia de carga entre alimentadores.

    Reporta por cada punto de enlace (NOP):
    - condiciones en ANILLO (cierre del tie),
    - máxima potencia transferible A→B y punto de seccionamiento,
    - máxima potencia transferible B→A y seccionamiento (viceversa),
    - estado final RADIAL de la transferencia.
    """
    cfg = _cfg()
    result = base_result(
        "load_transfer",
        bridge,
        message="Transferencia de carga A↔B (anillo → seccionamiento → radial)",
    )
    records: list[dict[str, Any]] = []
    violations: list[str] = []

    # LDF base
    if not _quick_ldf(bridge):
        result["ok"] = False
        result["status"] = StudyStatus.FAILED.value
        result["message"] = "LDF base no convergió; no se puede estudiar transferencias."
        result["summary"] = {"data_complete": False}
        result["data_quality"] = {
            "complete": False,
            "records_total": 0,
            "records_valid": 0,
            "records_missing": 1,
        }
        return result

    native: dict[str, Any] = {}
    if cfg.get("try_native_commands", True):
        native = _try_native(bridge)
        # Re-LDF tras comandos nativos
        _quick_ldf(bridge)

    ties = _open_tie_candidates(bridge, int(cfg.get("max_open_couplers", 40)))
    feeders = _collect_feeders(bridge)
    pairs = _feeder_pairs(feeders, int(cfg.get("max_pairs", 20)))

    if not ties:
        result["ok"] = False
        result["status"] = StudyStatus.NOT_APPLICABLE.value
        result["warning"] = (
            "No se hallaron acopladores/interruptores normalmente abiertos (NOP). "
            "Defina ElmCoup/StaSwitch abiertos entre alimentadores o use ComTieopt en PF."
        )
        result["message"] = result["warning"]
        result["native_commands"] = native
        result["summary"] = {
            "n_ties": 0,
            "n_feeders": len(feeders),
            "data_complete": False,
            "native_tried": native.get("tried") or [],
        }
        result["coverage"] = {"ties_total": 0, "transfer_blocks": 0, "ratio": 0.0}
        result["data_quality"] = {
            "complete": False,
            "records_total": 0,
            "records_valid": 0,
            "records_missing": 0,
        }
        return result

    transfers: list[dict[str, Any]] = []
    max_section = int(cfg.get("max_section_candidates", 15))

    # Si hay pares de feeders, usarlos; si no, evaluar solo por ties
    work_pairs: list[tuple[Any | None, Any | None]]
    if pairs:
        work_pairs = list(pairs)
    elif len(feeders) >= 1:
        work_pairs = [(feeders[0], feeders[1] if len(feeders) > 1 else None)]
    else:
        work_pairs = [(None, None)]

    for tie in ties[: int(cfg.get("max_pairs", 20))]:
        ring_info: dict[str, Any] = {}
        if cfg.get("ring_check", True):
            ring_info = _evaluate_ring(bridge, tie)
            records.append(
                {
                    "element": tie["name"],
                    "class": tie["class"],
                    "type": "ring_condition",
                    **{k: v for k, v in ring_info.items() if k != "violations"},
                }
            )
            if not ring_info.get("ok_limits", True):
                for v in ring_info.get("violations") or []:
                    violations.append(f"ANILLO[{tie['name']}]: {v}")

        exclude = {tie["name"]}
        sections = _section_candidates(bridge, exclude_names=exclude, limit=max_section)

        # Para cada par de alimentadores cercano / todos los pares limitados
        for fa, fb in work_pairs[:3]:
            # A → B
            ab = _best_transfer_for_direction(
                bridge,
                tie=tie,
                sections=sections,
                feeder_from=fa,
                feeder_to=fb,
            )
            # B → A
            ba = _best_transfer_for_direction(
                bridge,
                tie=tie,
                sections=sections,
                feeder_from=fb,
                feeder_to=fa,
            )

            block = {
                "tie": tie["name"],
                "ring": {
                    "ok": ring_info.get("ok_limits"),
                    "converged": ring_info.get("converged"),
                    "u_min": ring_info.get("u_min"),
                    "loading_max_pct": ring_info.get("loading_max_pct"),
                    "note": ring_info.get("note"),
                },
                "transfer_a_to_b": {
                    "feeder_from": object_name(fa) if fa else None,
                    "feeder_to": object_name(fb) if fb else None,
                    "max_transfer_mw": ab.get("max_transfer_mw"),
                    "section_point": ab.get("section_point"),
                    "feasible": ab.get("feasible"),
                    "final_topology": "radial",
                    "detail": ab.get("best"),
                },
                "transfer_b_to_a": {
                    "feeder_from": object_name(fb) if fb else None,
                    "feeder_to": object_name(fa) if fa else None,
                    "max_transfer_mw": ba.get("max_transfer_mw"),
                    "section_point": ba.get("section_point"),
                    "feasible": ba.get("feasible"),
                    "final_topology": "radial",
                    "detail": ba.get("best"),
                },
                "sequence": [
                    "1. Cerrar punto de enlace (condición ANILLO)",
                    "2. Abrir seccionador óptimo en alimentador origen",
                    "3. Dejar transferencia en RADIAL",
                ],
            }
            transfers.append(block)

            for direction, payload in (
                ("A→B", block["transfer_a_to_b"]),
                ("B→A", block["transfer_b_to_a"]),
            ):
                records.append(
                    {
                        "element": f"{tie['name']}|{direction}",
                        "class": "load_transfer",
                        "type": "transfer_limit",
                        "tie": tie["name"],
                        "direction": direction,
                        "feeder_from": payload.get("feeder_from"),
                        "feeder_to": payload.get("feeder_to"),
                        "max_transfer_mw": payload.get("max_transfer_mw"),
                        "section_point": payload.get("section_point"),
                        "feasible": payload.get("feasible"),
                        "final_topology": "radial",
                        "ring_ok": block["ring"].get("ok"),
                    }
                )
                if not payload.get("feasible"):
                    violations.append(
                        f"transferencia {direction} vía {tie['name']}: "
                        f"no factible o sin MW (sección={payload.get('section_point')})"
                    )

    # Mejor transferencia global
    best_mw = 0.0
    best_rec = None
    for t in transfers:
        for key in ("transfer_a_to_b", "transfer_b_to_a"):
            p = t.get(key) or {}
            mw = p.get("max_transfer_mw")
            if isinstance(mw, (int, float)) and p.get("feasible") and mw > best_mw:
                best_mw = float(mw)
                best_rec = {
                    "tie": t.get("tie"),
                    "direction": key,
                    "max_transfer_mw": mw,
                    "section_point": p.get("section_point"),
                    "feeder_from": p.get("feeder_from"),
                    "feeder_to": p.get("feeder_to"),
                }

    result["records"] = records
    result["violations"] = violations
    result["transfers"] = transfers
    result["native_commands"] = native
    result["ok"] = bool(transfers)
    result["status"] = (
        StudyStatus.SUCCESS.value if transfers else StudyStatus.PARTIAL.value
    )
    result["summary"] = {
        "n_ties": len(ties),
        "n_feeders": len(feeders),
        "n_transfer_blocks": len(transfers),
        "n_violations": len(violations),
        "best_transfer": best_rec,
        "max_feasible_transfer_mw": best_mw,
        "data_complete": bool(ties),
        "ring_then_radial": True,
        "note": (
            "La transferencia se evalúa en anillo (cierre NOP) y se concreta en radial "
            "abriendo el punto de seccionamiento. Viceversa A↔B incluida."
        ),
        "native_tried": native.get("tried") or [],
    }
    result["coverage"] = {
        "ties_total": len(ties),
        "transfer_blocks": len(transfers),
        "ratio": 1.0 if transfers else 0.0,
    }
    result["data_quality"] = {
        "complete": bool(transfers),
        "records_total": len(records),
        "records_valid": len(records),
        "records_missing": 0 if transfers else len(ties),
    }
    return result
