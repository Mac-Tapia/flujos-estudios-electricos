"""Agentes convolucionales (CNN) — representación tipo imagen/rejilla.

Torch opcional; fallback NumPy por correlaciones espaciales.

Literatura de referencia (CNN para screening N-1/N-2 y ranking de
contingencias): docs/bibliography.md #57-58.
"""

from __future__ import annotations

from typing import Any

import numpy as np


def scores_to_grid(costs: dict[str, float], criteria: list[str]) -> np.ndarray:
    """Vector de costos → imagen 1×C×C vía producto externo normalizado."""
    v = np.array([float(costs.get(c, 0.0)) for c in criteria], dtype=float)
    if v.size == 0:
        return np.zeros((1, 1, 1), dtype=float)
    outer = np.outer(v, v)
    scale = float(outer.max()) or 1.0
    grid = outer / scale
    return grid.reshape(1, grid.shape[0], grid.shape[1])


def _numpy_cnn_score(grid: np.ndarray) -> float:
    """Score heurístico: menor energía espacial → mejor escenario."""
    g = grid.squeeze()
    if g.ndim != 2 or g.size == 0:
        return 0.0
    # Correlación local aproximada con kernel 3x3 de suavizado
    k = np.array([[1, 2, 1], [2, 4, 2], [1, 2, 1]], dtype=float)
    k /= k.sum()
    pad = np.pad(g, 1, mode="edge")
    energy = 0.0
    h, w = g.shape
    for i in range(h):
        for j in range(w):
            patch = pad[i : i + 3, j : j + 3]
            energy += float((patch * k).sum())
    # Normalizar y convertir a utilidad (menos costo espacial → más utilidad)
    return float(1.0 / (1.0 + energy / max(h * w, 1)))


def _torch_cnn_score(grid: np.ndarray) -> float:
    import torch
    import torch.nn as nn

    class TinyCNN(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.conv = nn.Conv2d(1, 4, kernel_size=3, padding=1)
            self.fc = nn.Linear(4, 1)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            h = torch.relu(self.conv(x))
            h = h.mean(dim=(2, 3))
            return torch.sigmoid(self.fc(h))

    model = TinyCNN()
    model.eval()
    with torch.no_grad():
        t = torch.tensor(grid, dtype=torch.float32).unsqueeze(0)  # 1×1×C×C
        out = model(t)
    return float(out.item())


def run_cnn_agent(
    grid_tensor: Any = None,
    *,
    scenario_scores: dict[str, dict[str, float]] | None = None,
    criteria: list[str] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Evalúa cada escenario como rejilla C×C; devuelve ranking por utilidad CNN."""
    if scenario_scores is None:
        if grid_tensor is None:
            raise ValueError("run_cnn_agent requiere scenario_scores o grid_tensor")
        score = _try_score_grid(np.asarray(grid_tensor, dtype=float))
        return {"utilities": {"grid": score}, "ranking": ["grid"], "backend": "single_grid"}

    crit = criteria or sorted({c for row in scenario_scores.values() for c in row})
    utilities: dict[str, float] = {}
    backend = "numpy"
    use_torch = False
    try:
        import torch  # noqa: F401

        use_torch = True
        backend = "torch"
    except ImportError:
        pass

    for scenario, costs in scenario_scores.items():
        grid = scores_to_grid(costs, crit)
        if use_torch:
            utilities[scenario] = _torch_cnn_score(grid)
        else:
            utilities[scenario] = _numpy_cnn_score(grid)

    ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)
    return {"backend": backend, "utilities": utilities, "ranking": ranking, "criteria": crit}


def _try_score_grid(grid: np.ndarray) -> float:
    try:
        import torch  # noqa: F401

        g = grid
        if g.ndim == 2:
            g = g.reshape(1, g.shape[0], g.shape[1])
        return _torch_cnn_score(g)
    except ImportError:
        g = grid
        if g.ndim == 2:
            g = g.reshape(1, g.shape[0], g.shape[1])
        return _numpy_cnn_score(g)


__all__ = ["scores_to_grid", "run_cnn_agent"]
