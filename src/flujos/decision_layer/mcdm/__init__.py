"""Métodos de decisión multicriterio (MCDM).

Incluye suma ponderada, TOPSIS, Pareto, AHP, CRITIC y VIKOR.
Referencias: docs/bibliography.md (Deb 2002; Hwang & Yoon 1981; Saaty 1980;
Diakoulaki et al. 1995; Opricovic & Tzeng 2004; híbridos recientes NSGA-II +
AHP/CRITIC/entropy-TOPSIS/VIKOR #61-63, #65).

Validado (tests/unit/test_mcdm_nsga2_validation.py) contra: motor NSGA-II vs.
ZDT1 (Deb 2002); AHP vs. matriz perfectamente consistente (recuperación
exacta de pesos, Saaty 1980); TOPSIS/VIKOR vs. propiedad de monotonía por
dominancia (Opricovic & Tzeng 2004). Esa validación detectó y corrigió un
bug real en `vikor()`: `denom = f_star - f_minus` sin valor absoluto quedaba
negativo para criterios de costo (benefit_mask=False, el caso por defecto en
`apply_mcdm`), invirtiendo el ranking (la alternativa dominante recibía el
peor Q). Corregido con `denom = abs(f_star - f_minus)`.
"""

from __future__ import annotations

from typing import Any

import numpy as np


def weighted_sum(
    scores: dict[str, float],
    weights: dict[str, float],
) -> float:
    total_w = sum(weights.values()) or 1.0
    return sum(scores.get(k, 0.0) * (w / total_w) for k, w in weights.items())


def topsis(
    decision_matrix: list[list[float]],
    weights: list[float],
    benefit_mask: list[bool],
) -> list[float]:
    """TOPSIS clásico; devolver ranking de cercanía relativa."""
    x = np.asarray(decision_matrix, dtype=float)
    if x.size == 0:
        return []
    denom = np.sqrt((x**2).sum(axis=0))
    denom[denom == 0] = 1.0
    r = x / denom
    w = np.asarray(weights, dtype=float)
    w = w / (w.sum() or 1.0)
    v = r * w
    ideal = np.array(
        [v[:, j].max() if benefit_mask[j] else v[:, j].min() for j in range(v.shape[1])]
    )
    anti = np.array(
        [v[:, j].min() if benefit_mask[j] else v[:, j].max() for j in range(v.shape[1])]
    )
    d_pos = np.sqrt(((v - ideal) ** 2).sum(axis=1))
    d_neg = np.sqrt(((v - anti) ** 2).sum(axis=1))
    return list((d_neg / (d_pos + d_neg + 1e-12)).tolist())


def pareto_front(points: list[list[float]], *, minimize: bool = True) -> list[int]:
    """Índices no dominados (minimización por defecto)."""
    n = len(points)
    dominated = [False] * n
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            pi, pj = points[i], points[j]
            if minimize:
                better_or_eq = all(pj[k] <= pi[k] for k in range(len(pi)))
                strictly = any(pj[k] < pi[k] for k in range(len(pi)))
            else:
                better_or_eq = all(pj[k] >= pi[k] for k in range(len(pi)))
                strictly = any(pj[k] > pi[k] for k in range(len(pi)))
            if better_or_eq and strictly:
                dominated[i] = True
                break
    return [i for i, d in enumerate(dominated) if not d]


def _is_finite_score(row: dict[str, float], criterion: str) -> bool:
    if criterion not in row:
        return False
    try:
        return bool(np.isfinite(float(row[criterion])))
    except (TypeError, ValueError):
        return False


def scores_to_matrix(
    scenario_scores: dict[str, dict[str, float]],
    criteria: list[str] | None = None,
) -> tuple[list[str], list[str], list[list[float]]]:
    """Convierte scores observados en una matriz comparable, sin imputaciones.

    Si no se indican criterios se usa la intersección finita presente en todos
    los escenarios. Si se indican, cada celda debe existir y ser finita.
    """
    scenarios = list(scenario_scores.keys())
    if criteria is None:
        if not scenarios:
            criteria = []
        else:
            crit_set = set(scenario_scores[scenarios[0]])
            for scenario in scenarios[1:]:
                crit_set.intersection_update(scenario_scores[scenario])
            criteria = sorted(
                criterion
                for criterion in crit_set
                if all(
                    _is_finite_score(scenario_scores[scenario], criterion)
                    for scenario in scenarios
                )
            )
    missing = {
        scenario: [
            criterion
            for criterion in criteria
            if not _is_finite_score(scenario_scores[scenario], criterion)
        ]
        for scenario in scenarios
    }
    missing = {scenario: values for scenario, values in missing.items() if values}
    if missing:
        details = "; ".join(
            f"{scenario}: {', '.join(values)}" for scenario, values in missing.items()
        )
        raise ValueError(
            "La matriz MCDM contiene criterios ausentes o no finitos; "
            f"no se permite imputarlos ({details})."
        )
    matrix = [[float(scenario_scores[s][c]) for c in criteria] for s in scenarios]
    return scenarios, criteria, matrix


def _utility_from_costs(costs: dict[str, float], weights: dict[str, float]) -> float:
    """Utilidad = 1 - suma ponderada de costos (costos ya en [0, 1])."""
    return 1.0 - weighted_sum(costs, weights)


# ------------------------------------------------------------------ AHP / CRITIC


def ahp_weights(
    pairwise: list[list[float]] | np.ndarray,
    criteria: list[str],
) -> dict[str, Any]:
    """
    Pesos AHP por autovector principal (Saaty).

    `pairwise[i][j]` = importancia de criterio i vs j (escala 1–9).
    Devuelve pesos normalizados y ratio de consistencia (CR).
    """
    a = np.asarray(pairwise, dtype=float)
    n = a.shape[0]
    if a.shape != (n, n) or n != len(criteria):
        raise ValueError("pairwise debe ser n×n con n = len(criteria)")
    if n == 0:
        return {"weights": {}, "consistency_ratio": 0.0, "consistent": True}

    eigvals, eigvecs = np.linalg.eig(a)
    idx = int(np.argmax(np.real(eigvals)))
    vec = np.real(eigvecs[:, idx])
    vec = np.abs(vec)
    w = vec / (vec.sum() or 1.0)

    lam_max = float(np.real(eigvals[idx]))
    ci = (lam_max - n) / (n - 1) if n > 1 else 0.0
    # RI de Saaty (n=1..10+)
    ri_table = {
        1: 0.0,
        2: 0.0,
        3: 0.58,
        4: 0.90,
        5: 1.12,
        6: 1.24,
        7: 1.32,
        8: 1.41,
        9: 1.45,
        10: 1.49,
    }
    ri = ri_table.get(n, 1.49)
    cr = 0.0 if ri < 1e-12 else ci / ri

    weights = {c: float(w[i]) for i, c in enumerate(criteria)}
    return {
        "weights": weights,
        "lambda_max": lam_max,
        "consistency_index": float(ci),
        "consistency_ratio": float(cr),
        "consistent": bool(cr < 0.10),
    }


def critic_weights(
    scenario_scores: dict[str, dict[str, float]],
    criteria: list[str] | None = None,
) -> dict[str, float]:
    """
    Pesos objetivos CRITIC (Diakoulaki et al. 1995).

    Combina contraste (desviación estándar) y conflicto (1 - correlación).
    Matriz de decisión = costos por escenario (filas) × criterios (columnas).
    """
    scenarios, crit, matrix = scores_to_matrix(scenario_scores, criteria)
    if not scenarios or not crit:
        return {}
    x = np.asarray(matrix, dtype=float)
    # Normalizar columnas a [0, 1] (costos: menor mejor → invertir a beneficio)
    lo = x.min(axis=0)
    hi = x.max(axis=0)
    span = hi - lo
    span[span < 1e-12] = 1.0
    # Beneficio = 1 - costo normalizado
    b = 1.0 - (x - lo) / span

    sigma = b.std(axis=0, ddof=0)
    # Correlación entre criterios (evitar divide-by-zero si σ=0)
    if b.shape[0] < 2:
        corr = np.eye(len(crit))
    else:
        # Columnas constantes → correlación 0 con el resto
        safe = b.copy()
        for j in range(safe.shape[1]):
            if sigma[j] < 1e-12:
                safe[:, j] = np.linspace(0.0, 1.0, safe.shape[0])
        corr = np.corrcoef(safe, rowvar=False)
        if corr.ndim == 0:
            corr = np.array([[1.0]])
        corr = np.nan_to_num(corr, nan=0.0)
        np.fill_diagonal(corr, 1.0)

    conflict = np.sum(1.0 - corr, axis=1)
    info = sigma * conflict
    total = float(info.sum())
    if total <= 1e-12:
        equal = 1.0 / len(crit)
        return {criterion: equal for criterion in crit}
    return {c: float(info[i] / total) for i, c in enumerate(crit)}


def entropy_weights(
    scenario_scores: dict[str, dict[str, float]],
    criteria: list[str] | None = None,
) -> dict[str, float]:
    """Pesos por entropía de Shannon (alternativa objetiva a CRITIC)."""
    scenarios, crit, matrix = scores_to_matrix(scenario_scores, criteria)
    if not scenarios or not crit:
        return {}
    x = np.asarray(matrix, dtype=float)
    # Normalizar por columna (proporciones)
    col_sum = x.sum(axis=0)
    col_sum[col_sum < 1e-12] = 1.0
    p = x / col_sum
    k = 1.0 / np.log(max(len(scenarios), 2))
    e = -k * np.nansum(np.where(p > 0, p * np.log(p + 1e-12), 0.0), axis=0)
    d = np.clip(1.0 - e, 0.0, None)
    total = float(d.sum())
    if total <= 1e-12:
        equal = 1.0 / len(crit)
        return {criterion: equal for criterion in crit}
    return {c: float(d[i] / total) for i, c in enumerate(crit)}


def vikor(
    decision_matrix: list[list[float]],
    weights: list[float],
    *,
    benefit_mask: list[bool] | None = None,
    v: float = 0.5,
) -> list[float]:
    """
    VIKOR: índice Q (menor = mejor compromiso).

    Se devuelve utilidad = 1 - Q normalizado para homogeneizar con TOPSIS.
    """
    x = np.asarray(decision_matrix, dtype=float)
    if x.size == 0:
        return []
    n_alt, n_crit = x.shape
    mask = benefit_mask if benefit_mask is not None else [False] * n_crit
    w = np.asarray(weights, dtype=float)
    w = w / (w.sum() or 1.0)

    f_star = np.array(
        [x[:, j].max() if mask[j] else x[:, j].min() for j in range(n_crit)]
    )
    f_minus = np.array(
        [x[:, j].min() if mask[j] else x[:, j].max() for j in range(n_crit)]
    )
    # abs(): para criterios de costo (mask[j]=False) f_star<f_minus, y sin el
    # valor absoluto denom queda negativo — invierte el signo de S/R y hace
    # que la alternativa dominante (más cercana a f_star) reciba el peor Q.
    denom = np.abs(f_star - f_minus)
    denom[denom < 1e-12] = 1.0

    s = np.zeros(n_alt)
    r = np.zeros(n_alt)
    for i in range(n_alt):
        gaps = w * np.abs(f_star - x[i]) / denom
        s[i] = gaps.sum()
        r[i] = gaps.max()

    s_star, s_minus = s.min(), s.max()
    r_star, r_minus = r.min(), r.max()
    ds = (s_minus - s_star) if abs(s_minus - s_star) > 1e-12 else 1.0
    dr = (r_minus - r_star) if abs(r_minus - r_star) > 1e-12 else 1.0
    q = v * (s - s_star) / ds + (1.0 - v) * (r - r_star) / dr
    # Utilidad: menor Q → mayor score
    q_span = q.max() - q.min()
    if q_span < 1e-12:
        utils = np.ones(n_alt)
    else:
        utils = 1.0 - (q - q.min()) / q_span
    return list(utils.tolist())


def resolve_weights(
    method: str,
    criteria: list[str],
    *,
    scenario_scores: dict[str, dict[str, float]] | None = None,
    explicit: dict[str, float] | None = None,
    ahp_pairwise: list[list[float]] | None = None,
) -> dict[str, Any]:
    """
    Resuelve pesos según método: equal | explicit | critic | entropy | ahp.
    """
    method = (method or "equal").lower()
    if method == "explicit" or (method == "equal" and explicit):
        if explicit:
            total = sum(float(explicit.get(c, 0.0)) for c in criteria) or 1.0
            w = {c: float(explicit.get(c, 0.0)) / total for c in criteria}
            return {"method": "explicit", "weights": w}
    if method == "ahp":
        if ahp_pairwise is None:
            raise ValueError("weight_method='ahp' requiere ahp_pairwise")
        result = ahp_weights(ahp_pairwise, criteria)
        return {"method": "ahp", **result}
    if method == "critic":
        if scenario_scores is None:
            raise ValueError("weight_method='critic' requiere scenario_scores")
        w = critic_weights(scenario_scores, criteria)
        return {"method": "critic", "weights": w}
    if method == "entropy":
        if scenario_scores is None:
            raise ValueError("weight_method='entropy' requiere scenario_scores")
        w = entropy_weights(scenario_scores, criteria)
        return {"method": "entropy", "weights": w}
    # equal
    n = max(len(criteria), 1)
    return {"method": "equal", "weights": {c: 1.0 / n for c in criteria}}


def apply_mcdm(
    method: str,
    criteria_matrix: dict[str, Any],
    weights: dict[str, float] | None = None,
    *,
    scenario_scores: dict[str, dict[str, float]] | None = None,
) -> dict[str, Any]:
    """
    Aplica MCDM sobre costos numéricos por escenario/criterio.

    - weights: utilidad = 1 - weighted_sum(costos)
    - topsis / vikor: ranking por cercanía / compromiso
    - pareto: índices no dominados
    """
    if method == "confirm_with_user":
        raise RuntimeError(
            "Confirme el método MCDM (weights | pareto | topsis | vikor) antes de aplicar."
        )

    if scenario_scores is None:
        raise ValueError(
            "apply_mcdm requiere scenario_scores (dict escenario → criterio → costo)."
        )

    scenarios, criteria, matrix = scores_to_matrix(scenario_scores)
    if not scenarios:
        return {
            "method": method,
            "ranking": [],
            "utilities": {},
            "pareto_indices": [],
            "criteria": criteria,
        }
    if not criteria:
        raise ValueError(
            "No hay criterios observados y comparables entre todos los escenarios."
        )

    wdict = {c: float((weights or {}).get(c, 0.0)) for c in criteria}
    if not wdict:
        wdict = {c: 1.0 for c in criteria}
    if sum(wdict.values()) <= 1e-12:
        wdict = {c: 1.0 for c in criteria}
    wlist = [wdict[c] for c in criteria]

    if method == "weights":
        utilities = {
            s: _utility_from_costs(scenario_scores[s], wdict) for s in scenarios
        }
        ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)
        return {
            "method": method,
            "ranking": ranking,
            "utilities": utilities,
            "weights": wdict,
            "criteria": criteria,
        }

    if method == "topsis":
        closeness = topsis(matrix, wlist, benefit_mask=[False] * len(criteria))
        utilities = {s: float(c) for s, c in zip(scenarios, closeness)}
        ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)
        return {
            "method": method,
            "ranking": ranking,
            "utilities": utilities,
            "weights": wdict,
            "criteria": criteria,
        }

    if method == "vikor":
        utils = vikor(matrix, wlist, benefit_mask=[False] * len(criteria))
        utilities = {s: float(u) for s, u in zip(scenarios, utils)}
        ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)
        return {
            "method": method,
            "ranking": ranking,
            "utilities": utilities,
            "weights": wdict,
            "criteria": criteria,
        }

    if method == "pareto":
        indices = pareto_front(matrix, minimize=True)
        utilities = {
            s: _utility_from_costs(scenario_scores[s], wdict) for s in scenarios
        }
        front = [scenarios[i] for i in indices]
        front_sorted = sorted(front, key=lambda k: utilities[k], reverse=True)
        return {
            "method": method,
            "ranking": front_sorted,
            "utilities": utilities,
            "pareto_indices": indices,
            "pareto_scenarios": front,
            "weights": wdict,
            "criteria": criteria,
        }

    raise ValueError(f"Método MCDM desconocido: {method}")


def rank_weight_candidates(
    pareto_weights: list[dict[str, float]],
    scenario_scores: dict[str, dict[str, float]],
    criteria: list[str],
    *,
    mcdm_method: str = "topsis",
) -> dict[str, Any]:
    """
    Pipeline post-NSGA-II: cada vector de pesos del frente se evalúa como
    alternativa; TOPSIS/VIKOR elige el compromiso (literatura NSGA-II→TOPSIS).
    """
    if not pareto_weights:
        return {"ranking": [], "utilities": {}, "best_weights": {}, "method": mcdm_method}

    # Matriz: filas = candidatos de pesos; columnas = costo medio / max / spread
    rows = []
    for wdict in pareto_weights:
        costs = [weighted_sum(scenario_scores[s], wdict) for s in scenario_scores]
        mean_c = float(np.mean(costs)) if costs else 1.0
        max_c = float(np.max(costs)) if costs else 1.0
        spread = float(np.std(costs)) if costs else 0.0
        rows.append([mean_c, max_c, spread])

    obj_names = ["mean_cost", "max_cost", "spread"]
    w_obj = [1.0 / 3.0] * 3
    if mcdm_method == "vikor":
        utils = vikor(rows, w_obj, benefit_mask=[False, False, False])
    else:
        utils = topsis(rows, w_obj, benefit_mask=[False, False, False])

    labels = [f"w{i}" for i in range(len(pareto_weights))]
    utilities = {lab: float(u) for lab, u in zip(labels, utils)}
    ranking = sorted(utilities.keys(), key=lambda k: utilities[k], reverse=True)
    best_i = int(ranking[0][1:]) if ranking else 0
    return {
        "method": mcdm_method if mcdm_method in {"topsis", "vikor"} else "topsis",
        "objectives": obj_names,
        "ranking": ranking,
        "utilities": utilities,
        "best_index": best_i,
        "best_weights": pareto_weights[best_i],
        "candidates": [
            {"id": labels[i], "weights": pareto_weights[i], "objectives": rows[i]}
            for i in range(len(pareto_weights))
        ],
    }


__all__ = [
    "weighted_sum",
    "topsis",
    "pareto_front",
    "scores_to_matrix",
    "ahp_weights",
    "critic_weights",
    "entropy_weights",
    "vikor",
    "resolve_weights",
    "apply_mcdm",
    "rank_weight_candidates",
]
