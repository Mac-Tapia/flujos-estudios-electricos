"""ML / Deep Learning — predicción o aproximación de indicadores.

Sin MADRL / Gym / PettingZoo. sklearn opcional (fallback NumPy).

Literatura de referencia (ML como surrogate de fitness dentro de NSGA-II
para reducir evaluaciones costosas): docs/bibliography.md #59.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from flujos.decision_layer.mcdm import weighted_sum


def _feature_matrix(
    scenario_scores: dict[str, dict[str, float]],
    criteria: list[str],
) -> tuple[list[str], np.ndarray]:
    scenarios = list(scenario_scores.keys())
    x = np.array(
        [[float(scenario_scores[s].get(c, 0.0)) for c in criteria] for s in scenarios],
        dtype=float,
    )
    return scenarios, x


def _synthetic_targets(
    scenario_scores: dict[str, dict[str, float]],
    criteria: list[str],
    weights: dict[str, float] | None = None,
) -> np.ndarray:
    w = weights or {c: 1.0 for c in criteria}
    return np.array(
        [1.0 - weighted_sum(scenario_scores[s], w) for s in scenario_scores],
        dtype=float,
    )


class _WeightedAverageModel:
    """Fallback sin sklearn: utilidad = 1 - suma ponderada de costos."""

    def __init__(self, criteria: list[str], weights: dict[str, float]) -> None:
        self.criteria = criteria
        self.weights = weights
        self.backend = "numpy_weighted_average"

    def predict_rows(self, x: np.ndarray) -> np.ndarray:
        w = np.array([self.weights.get(c, 0.0) for c in self.criteria], dtype=float)
        total = w.sum() or 1.0
        w = w / total
        costs = x @ w
        return 1.0 - costs


def fit_predictor(
    criteria_matrix: dict[str, Any],
    *,
    scenario_scores: dict[str, dict[str, float]] | None = None,
    weights: dict[str, float] | None = None,
    criteria: list[str] | None = None,
    **kwargs: Any,
) -> Any:
    """
    Entrena predictor de utilidad por escenario.

    Features = costos por criterio. Target sintético = utilidad weighted_sum.
    """
    if scenario_scores is None:
        raise ValueError("fit_predictor requiere scenario_scores")
    crit = criteria or sorted({c for row in scenario_scores.values() for c in row})
    scenarios, x = _feature_matrix(scenario_scores, crit)
    if x.size == 0:
        return _WeightedAverageModel(crit, weights or {c: 1.0 for c in crit})

    y = _synthetic_targets(scenario_scores, crit, weights)
    wdict = weights or {c: 1.0 for c in crit}

    try:
        from sklearn.ensemble import RandomForestRegressor

        n_est = int(kwargs.get("n_estimators", 50))
        model = RandomForestRegressor(
            n_estimators=max(1, n_est),
            random_state=int(kwargs.get("random_state", 42)),
            max_depth=kwargs.get("max_depth", 4),
        )
        model.fit(x, y)
        model.criteria_ = crit  # type: ignore[attr-defined]
        model.scenarios_ = scenarios  # type: ignore[attr-defined]
        model.backend = "sklearn_rf"  # type: ignore[attr-defined]
        return model
    except ImportError:
        return _WeightedAverageModel(crit, wdict)


def predict(model: Any, criteria_matrix: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    """Predice utilidad por escenario. Acepta scenario_scores en kwargs."""
    scenario_scores: dict[str, dict[str, float]] | None = kwargs.get("scenario_scores")
    if scenario_scores is None:
        raise ValueError("predict requiere scenario_scores")

    criteria = getattr(model, "criteria_", None) or getattr(model, "criteria", None)
    if criteria is None:
        criteria = sorted({c for row in scenario_scores.values() for c in row})

    scenarios, x = _feature_matrix(scenario_scores, list(criteria))
    if hasattr(model, "predict_rows"):
        preds = model.predict_rows(x)
    else:
        preds = model.predict(x)

    utilities = {s: float(p) for s, p in zip(scenarios, preds)}
    ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)
    return {
        "backend": getattr(model, "backend", type(model).__name__),
        "utilities": utilities,
        "ranking": ranking,
    }


__all__ = ["fit_predictor", "predict"]
