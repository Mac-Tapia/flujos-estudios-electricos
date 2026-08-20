"""Objetivo fisico para entrenar surrogates sin confundirlos con el solver final."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from flujos.decision_layer.gnn import power_flow_residual


@dataclass(frozen=True)
class PhysicsInformedLossConfig:
    supervised_weight: float = 1.0
    physics_weight: float = 1.0

    def __post_init__(self) -> None:
        if self.supervised_weight < 0 or self.physics_weight <= 0:
            raise ValueError("physics_weight must be positive and supervised_weight non-negative")


def physics_informed_loss(
    predicted_v: np.ndarray,
    predicted_theta: np.ndarray,
    p_inj: np.ndarray,
    q_inj: np.ndarray,
    g: np.ndarray,
    b: np.ndarray,
    *,
    target_v: np.ndarray | None = None,
    target_theta: np.ndarray | None = None,
    config: PhysicsInformedLossConfig | None = None,
) -> dict[str, float]:
    """Combina error supervisado y residuo AC normalizado por numero de barras."""
    cfg = config or PhysicsInformedLossConfig()
    arrays = (predicted_v, predicted_theta, p_inj, q_inj)
    if len({np.asarray(item).shape for item in arrays}) != 1:
        raise ValueError("v, theta, p_inj and q_inj must have the same shape")
    n_bus = int(np.asarray(predicted_v).size)
    if n_bus == 0 or np.asarray(g).shape != (n_bus, n_bus) or np.asarray(b).shape != (n_bus, n_bus):
        raise ValueError("g and b must be square matrices matching the bus count")
    dp, dq = power_flow_residual(predicted_v, predicted_theta, p_inj, q_inj, g, b)
    physical = float(np.mean(dp**2 + dq**2))
    supervised = 0.0
    if (target_v is None) != (target_theta is None):
        raise ValueError("target_v and target_theta must be provided together")
    if target_v is not None and target_theta is not None:
        if target_v.shape != predicted_v.shape or target_theta.shape != predicted_theta.shape:
            raise ValueError("targets must match prediction shapes")
        supervised = float(
            np.mean((predicted_v - target_v) ** 2 + (predicted_theta - target_theta) ** 2)
        )
    total = cfg.supervised_weight * supervised + cfg.physics_weight * physical
    return {"total": total, "supervised": supervised, "physics": physical}


def surrogate_may_approve_investment() -> bool:
    """Politica deliberadamente inmutable: una PINN/GNN solo hace screening."""
    return False
