"""Validación numérica de MCDM + NSGA-II contra referencias verificables.

Alcance de esta validación (documentado explícitamente por precisión):
`run_evolutionary_search`/`run_plan_search` operan sobre vectores de pesos de
criterios o máscaras binarias de candidatos de refuerzo — NO sobre expansión
de topología de red. Por eso no se valida contra benchmarks de TEP (Garver
6-bus, IEEE 30-bus) citados en las tesis de docs/bibliography.md: ese
problema no es el que este código resuelve, y forzar la comparación sería
impreciso. En su lugar se valida:

1. El motor NSGA-II (`_nsga2_select` + `_crowding_distance` + `pareto_front`)
   contra ZDT1, el benchmark bi-objetivo estándar usado en el propio paper
   fundacional Deb et al. (2002) — docs/bibliography.md (Fundamentos) y #60.
   Curva de Pareto verdadera conocida analíticamente: f2 = 1 - sqrt(f1)
   (para g(x)=1, x1 en [0,1]).
2. AHP (`ahp_weights`) contra una matriz de comparación perfectamente
   consistente construida a partir de pesos conocidos (a_ij = w_i/w_j):
   propiedad matemática del método del autovector principal (Saaty 1980) —
   el autovector principal debe recuperar exactamente esos pesos y CR≈0.
3. TOPSIS/VIKOR contra propiedades de monotonía por dominancia (una
   alternativa que domina en todos los criterios debe rankear primero) —
   propiedad matemática de ambos métodos, no depende de un ejemplo
   numérico externo que pueda transcribirse mal de memoria.
"""

from __future__ import annotations

import numpy as np

from flujos.decision_layer.evolutionary import _crowding_distance, _nsga2_select
from flujos.decision_layer.mcdm import ahp_weights, pareto_front, topsis, vikor

# --------------------------------------------------------------------- ZDT1


def _zdt1_objectives(x: np.ndarray) -> np.ndarray:
    """ZDT1 (Zitzler, Deb & Thiele 2000): f1=x1; f2=g*(1-sqrt(f1/g)),
    g=1+9*mean(x[1:]). Frente verdadero (g=1): f2=1-sqrt(f1), f1 en [0,1]."""
    f1 = x[:, 0]
    g = 1.0 + 9.0 * np.mean(x[:, 1:], axis=1)
    f2 = g * (1.0 - np.sqrt(np.clip(f1 / g, 0.0, None)))
    return np.stack([f1, f2], axis=1)


def test_nsga2_select_engine_converges_to_zdt1_pareto_front():
    """Valida el motor de selección NSGA-II real del proyecto (no una
    reimplementación de prueba) contra el frente analítico de ZDT1."""
    rng = np.random.default_rng(0)
    n_var = 6
    pop_size = 50
    pop = rng.random((pop_size, n_var))

    for _ in range(120):
        offspring = pop + rng.normal(0, 0.15, size=pop.shape)
        offspring = np.clip(offspring, 0.0, 1.0)
        combined = np.vstack([pop, offspring])
        objs = _zdt1_objectives(combined)
        pop = _nsga2_select(combined, objs, pop_size)

    final_objs = _zdt1_objectives(pop)
    front_idx = pareto_front(final_objs.tolist(), minimize=True)
    front = final_objs[np.array(front_idx)]
    front = front[np.argsort(front[:, 0])]

    expected_f2 = 1.0 - np.sqrt(np.clip(front[:, 0], 0.0, 1.0))
    mean_abs_error = float(np.mean(np.abs(front[:, 1] - expected_f2)))

    assert mean_abs_error < 0.05, (
        f"frente NSGA-II se aparta {mean_abs_error:.4f} del ZDT1 analítico"
    )
    assert len(front) >= 8, "crowding distance debería mantener diversidad en el frente"


def test_crowding_distance_extremes_are_infinite():
    """Los puntos extremos del frente deben tener distancia de apiñamiento
    infinita (propiedad estándar de Deb et al. 2002, preserva los bordes)."""
    objs = np.array([[0.0, 3.0], [1.0, 2.0], [2.0, 1.0], [3.0, 0.0]])
    front = [0, 1, 2, 3]
    dist = _crowding_distance(objs, front)
    assert np.isinf(dist[0])
    assert np.isinf(dist[-1])


# --------------------------------------------------------------------- AHP


def test_ahp_recovers_exact_weights_from_consistent_matrix():
    """Matriz de comparación perfectamente consistente (a_ij = w_i/w_j):
    el método del autovector principal debe recuperar w exactamente y
    CR≈0 (propiedad matemática, Saaty 1980)."""
    criteria = ["costo", "confiabilidad", "tiempo"]
    true_w = np.array([0.6, 0.3, 0.1])
    pairwise = (true_w[:, None] / true_w[None, :]).tolist()

    result = ahp_weights(pairwise, criteria)
    recovered = np.array([result["weights"][c] for c in criteria])

    assert np.allclose(recovered, true_w, atol=1e-6)
    assert result["consistency_ratio"] < 1e-6
    assert result["consistent"] is True


def test_ahp_detects_inconsistent_matrix():
    """Matriz deliberadamente cíclica/inconsistente (A>B>C>A en preferencia)
    debe producir CR alto y consistent=False."""
    criteria = ["a", "b", "c"]
    pairwise = [
        [1.0, 9.0, 1.0 / 9.0],
        [1.0 / 9.0, 1.0, 9.0],
        [9.0, 1.0 / 9.0, 1.0],
    ]
    result = ahp_weights(pairwise, criteria)
    assert result["consistency_ratio"] > 0.10
    assert result["consistent"] is False


# --------------------------------------------------------------- TOPSIS/VIKOR


def test_topsis_ranks_dominant_alternative_first():
    """Propiedad de monotonía: una alternativa mejor o igual en todos los
    criterios (mínimo, ya que aquí menor=mejor/costo) debe rankear primero."""
    # 3 alternativas, 2 criterios de costo (menor=mejor); alt 0 domina a 1 y 2.
    matrix = [[1.0, 1.0], [5.0, 5.0], [3.0, 8.0]]
    closeness = topsis(matrix, weights=[0.5, 0.5], benefit_mask=[False, False])
    assert int(np.argmax(closeness)) == 0


def test_vikor_ranks_dominant_alternative_first():
    matrix = [[1.0, 1.0], [5.0, 5.0], [3.0, 8.0]]
    utils = vikor(matrix, weights=[0.5, 0.5], benefit_mask=[False, False])
    assert int(np.argmax(utils)) == 0


def test_topsis_symmetric_alternatives_tie():
    """Dos alternativas simétricas respecto al ideal deben obtener la misma
    cercanía relativa (propiedad de simetría de TOPSIS)."""
    matrix = [[1.0, 5.0], [5.0, 1.0], [3.0, 3.0]]
    closeness = topsis(matrix, weights=[0.5, 0.5], benefit_mask=[False, False])
    assert abs(closeness[0] - closeness[1]) < 1e-9
