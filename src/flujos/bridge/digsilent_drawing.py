"""Materializar propuestas de planificación en DigSILENT PowerFactory.

Crea una Variation de red con anotaciones / elementos gráficos de propuesta
(sin alterar el caso base). La verificación de corredores se hace vía KML
(Google Earth) — ver `flujos.geo`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def create_proposal_variation(
    bridge: Any,
    plan: dict[str, Any],
    *,
    name: str | None = None,
) -> dict[str, Any]:
    """
    Intenta crear IntVariation + IntFolder de propuestas en el proyecto activo.

    Si la API no permite crear objetos, devuelve instrucciones y lista de
    acciones para dibujo manual / script DPL.
    """
    if bridge is None or getattr(bridge, "app", None) is None:
        return {
            "ok": False,
            "error": "Bridge/PowerFactory no conectado",
            "actions": (plan or {}).get("actions") or [],
        }

    app = bridge.app
    var_name = name or f"FLUJOS_PROPUESTA_{_stamp()}"
    actions = list((plan or {}).get("actions") or [])
    created: list[str] = []
    notes: list[str] = []

    try:
        # Preferir carpeta de Network Model / Variations
        root = None
        for getter in ("GetProjectFolder", "GetActiveProject"):
            try:
                if getter == "GetProjectFolder":
                    root = app.GetProjectFolder("netdat") or app.GetProjectFolder("scheme")
                else:
                    root = app.GetActiveProject()
                if root is not None:
                    break
            except Exception:
                continue
        if root is None:
            raise RuntimeError("No se pudo obtener carpeta de proyecto PF")

        variation = None
        for cls in ("IntVariation", "IntFolder"):
            try:
                variation = root.CreateObject(cls, var_name)
                if variation is not None:
                    created.append(f"{cls}:{var_name}")
                    break
            except Exception as exc:
                notes.append(f"CreateObject({cls}) falló: {exc}")

        # Descriptores de cada intervención como IntDesc / GenText si existe
        for i, act in enumerate(actions):
            label = (
                f"PROP_{i:02d}_{act.get('action')}_{act.get('element')}"
            )[:60]
            desc = (
                f"Propuesta flujos | action={act.get('action')} | "
                f"element={act.get('element')} | sev={act.get('severity')} | "
                f"inv={act.get('investment_proxy')} | "
                f"Normativa: COES PR-08/PR-20 + IEEE/IEC planning"
            )
            obj = None
            if variation is not None:
                for cls in ("IntDesc", "ElmSite", "GenText"):
                    try:
                        obj = variation.CreateObject(cls, label)
                        if obj is not None:
                            break
                    except Exception:
                        continue
            if obj is not None:
                for attr, val in (("desc", desc), ("for_name", label), ("loc_name", label)):
                    try:
                        setattr(obj, attr, val)
                    except Exception:
                        pass
                created.append(label)
            else:
                notes.append(f"Sin objeto gráfico para {label}; registrar en KML/mapa")

        return {
            "ok": True,
            "variation_name": var_name,
            "created": created,
            "n_actions": len(actions),
            "notes": notes,
            "message": (
                "Variation/anotaciones creadas en PowerFactory. "
                "Verifique el trazado de vías en Google Earth (KML exportado) "
                "antes de congelar la geometría definitiva."
            ),
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "variation_name": var_name,
            "actions": actions,
            "notes": notes,
            "message": (
                "No se pudo dibujar automáticamente en PF. "
                "Use el KML/mapa y cree la Variation manualmente con las acciones listadas."
            ),
        }


__all__ = ["create_proposal_variation"]
