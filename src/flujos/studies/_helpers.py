"""Helpers compartidos para extracción de atributos PowerFactory."""

from __future__ import annotations

import re
from typing import Any

from flujos.contracts import make_study_result

_YEAR_RE = re.compile(r"(20\d{2})")


def safe_attr(obj: Any, name: str, default: Any = None) -> Any:
    try:
        val = getattr(obj, name, default)
        if callable(val):
            return default
        return val
    except Exception:
        return default


def pf_attr(obj: Any, *names: str, default: Any = None) -> Any:
    """Lee el primer atributo disponible (getattr o GetAttribute)."""
    if obj is None:
        return default
    for name in names:
        try:
            val = getattr(obj, name, None)
            if val is not None and not callable(val):
                return val
        except Exception:
            pass
        getter = getattr(obj, "GetAttribute", None)
        if callable(getter):
            try:
                val = getter(name)
                if val is not None:
                    return val
            except Exception:
                pass
    return default


def object_name(obj: Any) -> str:
    return str(safe_attr(obj, "loc_name", "") or getattr(obj, "loc_name", "unknown"))


def active_scenario_name(bridge: Any) -> str:
    sc = bridge.app.GetActiveStudyCase()
    return sc.loc_name if sc is not None else "unknown"


def base_result(study: str, bridge: Any, **extra: Any) -> dict[str, Any]:
    return make_study_result(study, active_scenario_name(bridge), **extra)


def quick_ldf(bridge: Any) -> bool:
    """Ejecuta ComLdf en modo balanceado rápido (iopt_net=0). True si converge."""
    try:
        cmd = bridge._get_command("ComLdf")
    except Exception:
        return False
    try:
        if hasattr(cmd, "iopt_net"):
            cmd.iopt_net = 0
        return cmd.Execute() == 0
    except Exception:
        return False


# Atributos de resultado post-LDF (ya reflejan scale) y de setpoint nominal.
P_MEASURED_ATTRS = ("m:P:bus1", "m:Psum:bus1", "m:P")
P_SETPOINT_ATTRS = ("plini", "pgini", "P")
Q_MEASURED_ATTRS = ("m:Q:bus1", "m:Qsum:bus1", "m:Q")
Q_SETPOINT_ATTRS = ("qlini", "qgini", "Q")


def load_scale_factor(load: Any) -> float:
    """Factor de escala de la carga (`scale` / `scale0`); 1.0 si no existe."""
    scale = pf_attr(load, "scale", "scale0", default=1.0)
    return float(scale) if isinstance(scale, (int, float)) else 1.0


def _effective_power(
    load: Any, measured: tuple[str, ...], setpoint: tuple[str, ...]
) -> float | None:
    """
    Valor efectivo (signo preservado) de una magnitud de carga.

    Prioriza el resultado medido post-flujo de potencia (m:P/m:Q, que ya
    refleja scale/scale0 tras resolver). Si no hay resultado medido (p.ej.
    antes de correr un LDF), cae a `setpoint · scale` — fórmula oficial
    DIgSILENT TechRef General Load: "P = scale · P0" (P0 = plini; el mismo
    factor aplica a Q0 = qlini). No usar `plini`/`qlini` sin escalar: son
    setpoints nominales, no la potencia entregada real.
    """
    val = pf_attr(load, *measured)
    if isinstance(val, (int, float)):
        return float(val)
    val0 = pf_attr(load, *setpoint)
    if isinstance(val0, (int, float)):
        return float(val0) * load_scale_factor(load)
    return None


def load_effective_pq(load: Any) -> tuple[float | None, float | None]:
    """(P_MW, Q_Mvar) efectivos de una carga, con signo. None si no hay dato."""
    return (
        _effective_power(load, P_MEASURED_ATTRS, P_SETPOINT_ATTRS),
        _effective_power(load, Q_MEASURED_ATTRS, Q_SETPOINT_ATTRS),
    )


def load_active_power_mw(load: Any) -> float | None:
    """Magnitud de la potencia activa efectiva (ver `_effective_power`)."""
    p = _effective_power(load, P_MEASURED_ATTRS, P_SETPOINT_ATTRS)
    return abs(p) if p is not None else None


def system_load_mw(bridge: Any) -> float:
    """Suma la potencia activa efectiva (`load_active_power_mw`) de todas
    las cargas activas."""
    total = 0.0
    for load in list(bridge.cache.loads or []):
        p = load_active_power_mw(load)
        if p is not None:
            total += p
    return total


def extract_year(name: Any) -> str | None:
    """Extrae un año 20xx de un nombre de escenario/caso de estudio."""
    match = _YEAR_RE.search(str(name) if name is not None else "")
    return match.group(1) if match else None


def collect_pf_messages(app: Any, *, limit: int = 40) -> list[str]:
    """
    Intenta leer mensajes recientes del output de PowerFactory.
    La API varía por versión; devolver lista vacía no es error.
    """
    if app is None:
        return []
    messages: list[str] = []

    for method_name in (
        "GetOutputWindow",
        "GetMessageWindow",
        "GetErrorMessage",
        "GetLastError",
    ):
        method = getattr(app, method_name, None)
        if not callable(method):
            continue
        try:
            out = method()
        except Exception:
            continue
        if out is None:
            continue
        if isinstance(out, str) and out.strip():
            messages.append(out.strip())
            continue
        # Ventana de salida con GetContent / GetContents
        for content_name in ("GetContent", "GetContents", "GetMessages"):
            content = getattr(out, content_name, None)
            if not callable(content):
                continue
            try:
                items = content()
            except TypeError:
                try:
                    items = content(0)
                except Exception:
                    items = None
            except Exception:
                items = None
            if not items:
                continue
            if isinstance(items, str):
                messages.append(items.strip())
            else:
                for item in list(items)[-limit:]:
                    text = str(item).strip()
                    if text:
                        messages.append(text)
            break

    # Deduplicar preservando orden
    seen: set[str] = set()
    unique: list[str] = []
    for m in messages:
        if m not in seen:
            seen.add(m)
            unique.append(m)
    return unique[-limit:]


def diagnose_ldf_failure(
    *,
    execute_code: int | None,
    buses_with_u: int,
    n_buses: int,
    year: str | None,
    pf_messages: list[str] | None = None,
    attempts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Heurística de causa raíz cuando ComLdf no converge (sin inventar éxito)."""
    hints: list[str] = []
    code = execute_code
    if code == 1:
        hints.append(
            "Execute()=1: PowerFactory reportó no convergencia (despacho, "
            "topología, límites o caso de estudio incompleto)."
        )
    elif code not in (None, 0):
        hints.append(f"Execute()={code}: código de error distinto de 0/1.")

    if n_buses and buses_with_u == 0:
        hints.append(
            "Ninguna barra con m:u — el flujo no dejó resultados (isla sin slack, "
            "red no energizada o fallo total del solver)."
        )
    elif n_buses and buses_with_u < 0.5 * n_buses:
        hints.append(
            f"Solo {buses_with_u}/{n_buses} barras con tensión — posible red "
            "parcialmente desconectada o variación (Vacios/stage) incompleta."
        )

    if year and int(year) >= 2030:
        hints.append(
            f"Horizonte {year}≥2030: revisar Operation Scenario de demanda, "
            "etapa Vacios/SPL del año, generación futura y límites Q."
        )

    msg_blob = " ".join(pf_messages or []).lower()
    keyword_hints = (
        ("not converge", "Mensaje PF: no convergencia del flujo."),
        ("no converge", "Mensaje PF: no convergencia del flujo."),
        ("singular", "Matriz singular / topología inválida."),
        ("island", "Islas sin referencia de tensión (slack)."),
        ("reactive", "Problema de potencia reactiva / límites Q."),
        ("voltage", "Problema de tensión reportado por PF."),
        ("overload", "Sobrecarga reportada durante el cálculo."),
        ("generation", "Balance de generación insuficiente o mal despachado."),
        ("load", "Carga no alimentable o desbalance P/Q."),
    )
    for key, hint in keyword_hints:
        if key in msg_blob and hint not in hints:
            hints.append(hint)

    if attempts:
        codes = {a.get("execute_code") for a in attempts}
        if codes == {1} or (1 in codes and 0 not in codes):
            hints.append(
                "Todos los modos iopt_net probaron Execute()!=0 — no es solo "
                "opción de cálculo; falta dato o escenario en el modelo."
            )

    return {
        "execute_code": execute_code,
        "buses_with_u": buses_with_u,
        "n_buses": n_buses,
        "year": year,
        "likely_causes": hints,
        "pf_messages": list(pf_messages or [])[-15:],
        "missing_model_data": bool(
            year and int(year) >= 2030 and (code == 1 or buses_with_u == 0)
        ),
    }
