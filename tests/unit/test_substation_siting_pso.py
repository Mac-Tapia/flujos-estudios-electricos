"""Tests del refinamiento PSO para siting de subestaciones (sin PowerFactory).

Metodología: Bosisio et al. (2022), docs/bibliography.md #77
("Voronoi Diagram and Particle Swarm Optimization Method").
"""

from __future__ import annotations

import numpy as np

from flujos.studies.substation_siting import (
    _lloyd_weighted,
    _pso_refine_seeds,
    _weighted_kmeans_cost,
    run,
)


def _two_cluster_points(seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    cluster_a = rng.normal(loc=[0.0, 0.0], scale=0.01, size=(15, 2))
    cluster_b = rng.normal(loc=[1.0, 1.0], scale=0.01, size=(15, 2))
    coords = np.vstack([cluster_a, cluster_b])
    loads = np.abs(rng.normal(loc=1.0, scale=0.2, size=coords.shape[0])) + 0.1
    return coords, loads


def test_weighted_kmeans_cost_zero_when_seeds_match_single_point_cluster():
    coords = np.array([[0.0, 0.0], [0.0, 0.0]])
    loads = np.array([1.0, 1.0])
    seeds = np.array([[0.0, 0.0]])
    assert _weighted_kmeans_cost(coords, loads, seeds) == 0.0


def test_pso_refine_never_worse_than_lloyd():
    """Garantía estructural: una partícula ancla en la solución de Lloyd
    asegura costo_pso <= costo_lloyd (nunca empeora)."""
    coords, loads = _two_cluster_points(seed=1)
    seeds0, labels0, _ = _lloyd_weighted(
        coords, loads, k=2, max_iter=50, tol=1e-6, bandwidth=0.05
    )
    cost_lloyd_direct = _weighted_kmeans_cost(coords, loads, seeds0)

    refined, cost_lloyd, cost_pso = _pso_refine_seeds(
        coords, loads, seeds0, n_particles=15, n_iter=25, seed=7
    )

    assert abs(cost_lloyd - cost_lloyd_direct) < 1e-9
    assert cost_pso <= cost_lloyd + 1e-9


def test_pso_refine_finds_two_well_separated_clusters():
    """Con dos clusters muy separados, tanto Lloyd como PSO deben ubicar
    una semilla por cluster (verificable analíticamente: ~[0,0] y ~[1,1])."""
    coords, loads = _two_cluster_points(seed=2)
    seeds0, _, _ = _lloyd_weighted(coords, loads, k=2, max_iter=50, tol=1e-6, bandwidth=0.05)
    refined, _, _ = _pso_refine_seeds(coords, loads, seeds0, n_particles=15, n_iter=25, seed=3)

    centers = sorted(refined.tolist(), key=lambda c: c[0])
    assert np.linalg.norm(np.array(centers[0]) - np.array([0.0, 0.0])) < 0.15
    assert np.linalg.norm(np.array(centers[1]) - np.array([1.0, 1.0])) < 0.15


def test_run_with_csv_fallback_and_pso_refine(tmp_path, monkeypatch):
    """Integración: run() con pso_refine habilitado no debe romper la
    estructura de salida existente (fuente CSV, sin PowerFactory)."""
    csv_path = tmp_path / "load_points_siting.csv"
    rng = np.random.default_rng(5)
    rows = ["name,lat,lon,p_mw,customers"]
    for i in range(12):
        lat = 0.0 + rng.normal(0, 0.01) if i < 6 else 1.0 + rng.normal(0, 0.01)
        lon = 0.0 + rng.normal(0, 0.01) if i < 6 else 1.0 + rng.normal(0, 0.01)
        rows.append(f"L{i},{lat},{lon},{1.0 + i * 0.1},{10 * i}")
    csv_path.write_text("\n".join(rows), encoding="utf-8")

    import flujos.config as app_config

    monkeypatch.setattr(app_config, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        app_config,
        "study_section",
        lambda name: {
            "k": 2,
            "min_points_with_gps": 5,
            "csv_fallback": "load_points_siting.csv",
            "pso_refine": True,
            "pso_particles": 10,
            "pso_iters": 15,
            "pso_seed": 11,
        }
        if name == "substation_siting"
        else {},
    )

    out = run(bridge=None)
    assert out["ok"] is True
    assert out["status"] == "success"
    assert out["summary"]["method"] == "weighted_voronoi_lloyd_pso"
    assert out["summary"]["pso_refine"] is not None
    assert "cost_lloyd" in out["summary"]["pso_refine"]
    assert len(out["substations"]) == 2
