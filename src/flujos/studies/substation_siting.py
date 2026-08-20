"""Ubicación óptima de subestaciones de distribución (Voronoi + densidad de carga).

Algoritmo: semilla por densidad → Lloyd ponderado (centroides de celdas Voronoi
ponderados por demanda). Fuentes de datos: GPS PowerFactory o CSV fallback.

Referencias:
- Teorema / diagramas de Voronoi aplicados a siting de SE de distribución.
- Densidad de carga espacial como peso w_i = P_i (MW).
- GIS + Voronoi/PSO, K-means/Lloyd sobre perfiles de carga: docs/bibliography.md #77-80.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from flujos import config as app_config
from flujos.contracts import StudyStatus
from flujos.studies._helpers import (
    base_result,
    load_active_power_mw,
    object_name,
    pf_attr,
    safe_attr,
)

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge


def _siting_cfg() -> dict[str, Any]:
    defaults = {
        "k": 3,
        "min_points_with_gps": 5,
        "csv_fallback": "templates/digsilent_data/load_points_siting.csv",
        "reserve_factor": 1.25,
        "max_iter": 50,
        "tol_deg": 1.0e-5,
        "bandwidth_deg": 0.02,
        "pso_refine": False,
        "pso_particles": 20,
        "pso_iters": 40,
        "pso_seed": None,
    }
    sec = app_config.study_section("substation_siting")
    defaults.update(sec or {})
    return defaults


def _gps_of(obj: Any) -> tuple[float, float] | None:
    for lat_k, lon_k in (
        ("GPSlat", "GPSlon"),
        ("e:GPSlatitude", "e:GPSlongitude"),
        ("lat", "lon"),
    ):
        lat = pf_attr(obj, lat_k) if ":" in lat_k else safe_attr(obj, lat_k)
        lon = pf_attr(obj, lon_k) if ":" in lon_k else safe_attr(obj, lon_k)
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            if abs(float(lat)) > 1e-6 or abs(float(lon)) > 1e-6:
                return float(lat), float(lon)
    return None


def _loads_from_pf(bridge: PowerFactoryBridge) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for load in list(bridge.cache.loads or []):
        gps = _gps_of(load)
        if gps is None:
            # Intentar barra conectada
            bus = safe_attr(load, "bus1") or safe_attr(load, "cterm")
            if bus is not None:
                gps = _gps_of(bus)
        if gps is None:
            continue
        # Peso de densidad de carga w_i = P_i: debe ser la potencia *efectiva*
        # (resultado LDF, o plini·scale), no el setpoint nominal sin escalar —
        # con scale≠1 el centroide ponderado se sesga hacia el centro equivocado.
        p = load_active_power_mw(load)
        p_mw = float(p) if p is not None else 0.0
        cust = pf_attr(load, "ncustomer", "customers")
        points.append(
            {
                "name": object_name(load),
                "lat": gps[0],
                "lon": gps[1],
                "p_mw": p_mw if p_mw > 0 else 0.01,
                "customers": float(cust) if isinstance(cust, (int, float)) else 0.0,
                "source": "powerfactory",
            }
        )
    return points


def _loads_from_csv(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    points: list[dict[str, Any]] = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            try:
                lat = float(row.get("lat") or row.get("latitude") or "")
                lon = float(row.get("lon") or row.get("longitude") or "")
            except (TypeError, ValueError):
                continue
            try:
                p_mw = float(row.get("p_mw") or row.get("P_mw") or 0.01)
            except (TypeError, ValueError):
                p_mw = 0.01
            try:
                cust = float(row.get("customers") or 0)
            except (TypeError, ValueError):
                cust = 0.0
            name = str(row.get("name") or row.get("pf_name") or f"load_{len(points)}")
            points.append(
                {
                    "name": name,
                    "lat": lat,
                    "lon": lon,
                    "p_mw": max(p_mw, 0.01),
                    "customers": cust,
                    "source": "csv",
                }
            )
    return points


def _collect_load_points(bridge: PowerFactoryBridge | None, cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    points: list[dict[str, Any]] = []
    if bridge is not None:
        points = _loads_from_pf(bridge)
    min_gps = int(cfg.get("min_points_with_gps", 5))
    if len(points) >= min_gps:
        return points, "powerfactory"

    csv_rel = str(cfg.get("csv_fallback") or "templates/digsilent_data/load_points_siting.csv")
    csv_path = Path(csv_rel)
    if not csv_path.is_absolute():
        csv_path = app_config.REPO_ROOT / csv_path
    csv_points = _loads_from_csv(csv_path)
    if csv_points:
        return csv_points, "csv_fallback"
    if points:
        return points, "powerfactory_partial"
    return [], "none"


def _density_weights(coords: np.ndarray, loads: np.ndarray, bandwidth: float) -> np.ndarray:
    """Kernel gaussiano espacial × potencia → densidad relativa en cada punto."""
    n = coords.shape[0]
    dens = np.zeros(n, dtype=float)
    bw2 = max(bandwidth, 1e-6) ** 2
    for i in range(n):
        d2 = np.sum((coords - coords[i]) ** 2, axis=1)
        kern = np.exp(-0.5 * d2 / bw2)
        dens[i] = float(np.sum(kern * loads))
    # Combinar con carga propia
    w = dens * loads
    w = np.maximum(w, loads)
    return w


def _init_seeds(coords: np.ndarray, weights: np.ndarray, k: int) -> np.ndarray:
    """Semillas: k puntos de mayor densidad (con separación mínima)."""
    order = np.argsort(-weights)
    seeds: list[np.ndarray] = []
    min_sep = 1e-3
    for idx in order:
        pt = coords[idx]
        if all(np.linalg.norm(pt - s) >= min_sep for s in seeds):
            seeds.append(pt.copy())
        if len(seeds) >= k:
            break
    while len(seeds) < k:
        # Rellenar con puntos aleatorios del convex hull aproximado
        j = int(np.random.randint(0, coords.shape[0]))
        seeds.append(coords[j].copy())
    return np.vstack(seeds)


def _assign_voronoi(coords: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """Asignación a celda Voronoi = vecino más cercano a la semilla."""
    # Distancia euclídea en grados (suficiente para áreas locales)
    d = np.sum((coords[:, None, :] - seeds[None, :, :]) ** 2, axis=2)
    return np.argmin(d, axis=1)


def _lloyd_weighted(
    coords: np.ndarray,
    loads: np.ndarray,
    k: int,
    *,
    max_iter: int,
    tol: float,
    bandwidth: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    weights = _density_weights(coords, loads, bandwidth)
    seeds = _init_seeds(coords, weights, k)
    labels = _assign_voronoi(coords, seeds)

    for _ in range(max_iter):
        new_seeds = seeds.copy()
        for j in range(k):
            mask = labels == j
            if not np.any(mask):
                # Re-sembrar en punto de mayor peso no cubierto
                new_seeds[j] = coords[int(np.argmax(weights))]
                continue
            w = loads[mask]
            w_sum = float(np.sum(w))
            if w_sum <= 0:
                new_seeds[j] = coords[mask].mean(axis=0)
            else:
                new_seeds[j] = (coords[mask] * w[:, None]).sum(axis=0) / w_sum
        shift = float(np.linalg.norm(new_seeds - seeds))
        seeds = new_seeds
        labels = _assign_voronoi(coords, seeds)
        if shift < tol:
            break

    # Voronoi formal (scipy) para geometría exportable
    try:
        from scipy.spatial import Voronoi

        _ = Voronoi(seeds)  # valida geometría; celdas vía labels
    except Exception:
        pass

    return seeds, labels, weights


def _weighted_kmeans_cost(coords: np.ndarray, weights: np.ndarray, seeds: np.ndarray) -> float:
    """Costo k-medias ponderado: Σ w_i·dist²(carga_i, semilla de su celda).
    Es el mismo objetivo que minimiza (localmente) `_lloyd_weighted`."""
    labels = _assign_voronoi(coords, seeds)
    cost = 0.0
    for j in range(seeds.shape[0]):
        mask = labels == j
        if not np.any(mask):
            continue
        d2 = np.sum((coords[mask] - seeds[j]) ** 2, axis=1)
        cost += float(np.sum(weights[mask] * d2))
    return cost


def _pso_refine_seeds(
    coords: np.ndarray,
    loads: np.ndarray,
    seeds0: np.ndarray,
    *,
    n_particles: int,
    n_iter: int,
    seed: int | None,
) -> tuple[np.ndarray, float, float]:
    """
    Refinamiento por enjambre de partículas (PSO) de las semillas Voronoi
    obtenidas por Lloyd, para escapar de mínimos locales — Bosisio et al.
    (2022), docs/bibliography.md #77: "GIS-Based… Voronoi Diagram and
    Particle Swarm Optimization Method" para siting de subestaciones.

    Minimiza el mismo costo k-medias ponderado que Lloyd (`_weighted_kmeans_cost`);
    una partícula arranca exactamente en la solución de Lloyd, por lo que el
    resultado nunca es peor que Lloyd solo (se conserva el mejor global).

    Devuelve (semillas_refinadas, costo_lloyd, costo_pso).
    """
    rng = np.random.default_rng(seed)
    k = seeds0.shape[0]
    lo = coords.min(axis=0)
    hi = coords.max(axis=0)
    span = np.maximum(hi - lo, 1e-6)

    cost_lloyd = _weighted_kmeans_cost(coords, loads, seeds0)

    positions = seeds0[None, :, :] + rng.normal(0, 0.1, size=(n_particles, k, 2)) * span
    positions[0] = seeds0  # partícula-ancla: garantiza no empeorar respecto a Lloyd
    velocities = np.zeros_like(positions)

    w_inertia, c1, c2 = 0.6, 1.5, 1.5
    pbest = positions.copy()
    pbest_cost = np.array([_weighted_kmeans_cost(coords, loads, p) for p in positions])
    gbest_idx = int(np.argmin(pbest_cost))
    gbest = pbest[gbest_idx].copy()
    gbest_cost = float(pbest_cost[gbest_idx])

    for _ in range(max(0, n_iter)):
        r1 = rng.random(positions.shape)
        r2 = rng.random(positions.shape)
        velocities = (
            w_inertia * velocities
            + c1 * r1 * (pbest - positions)
            + c2 * r2 * (gbest[None, :, :] - positions)
        )
        positions = np.clip(positions + velocities, lo - 0.2 * span, hi + 0.2 * span)

        costs = np.array([_weighted_kmeans_cost(coords, loads, p) for p in positions])
        improved = costs < pbest_cost
        pbest[improved] = positions[improved]
        pbest_cost[improved] = costs[improved]

        best_idx = int(np.argmin(pbest_cost))
        if pbest_cost[best_idx] < gbest_cost:
            gbest = pbest[best_idx].copy()
            gbest_cost = float(pbest_cost[best_idx])

    return gbest, cost_lloyd, gbest_cost


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def run(bridge: PowerFactoryBridge | None = None) -> dict[str, Any]:
    """
    Ubica k SE de distribución minimizando desbalance de demanda por celda Voronoi.
    """
    cfg = _siting_cfg()
    k = max(1, int(cfg.get("k", 3)))
    reserve = float(cfg.get("reserve_factor", 1.25))

    if bridge is not None:
        result = base_result("substation_siting", bridge, message="Voronoi + densidad de carga")
    else:
        result = {
            "ok": True,
            "study": "substation_siting",
            "scenario": "offline",
            "message": "Voronoi + densidad (CSV)",
            "violations": [],
            "records": [],
        }

    points, source = _collect_load_points(bridge, cfg)
    if len(points) < k:
        result["ok"] = False
        result["status"] = (
            StudyStatus.NOT_AVAILABLE.value
            if not points
            else StudyStatus.PARTIAL.value
        )
        result["warning"] = (
            f"Se necesitan ≥{k} puntos de carga con GPS o CSV; "
            f"hay {len(points)} (fuente={source})."
        )
        result["message"] = result["warning"]
        result["summary"] = {
            "n_points": len(points),
            "k": k,
            "source": source,
            "data_complete": False,
        }
        result["coverage"] = {
            "points_required": k,
            "points_available": len(points),
            "ratio": min(1.0, len(points) / k),
        }
        result["data_quality"] = {
            "complete": False,
            "records_total": len(points),
            "records_valid": len(points),
            "records_missing": max(0, k - len(points)),
        }
        return result

    coords = np.array([[p["lat"], p["lon"]] for p in points], dtype=float)
    loads = np.array([p["p_mw"] for p in points], dtype=float)

    seeds, labels, dens_w = _lloyd_weighted(
        coords,
        loads,
        k,
        max_iter=int(cfg.get("max_iter", 50)),
        tol=float(cfg.get("tol_deg", 1e-5)),
        bandwidth=float(cfg.get("bandwidth_deg", 0.02)),
    )

    pso_info: dict[str, Any] | None = None
    if bool(cfg.get("pso_refine", False)) and coords.shape[0] >= k:
        refined, cost_lloyd, cost_pso = _pso_refine_seeds(
            coords,
            loads,
            seeds,
            n_particles=int(cfg.get("pso_particles", 20)),
            n_iter=int(cfg.get("pso_iters", 40)),
            seed=cfg.get("pso_seed"),
        )
        pso_info = {
            "cost_lloyd": cost_lloyd,
            "cost_pso": cost_pso,
            "improved": cost_pso < cost_lloyd - 1e-12,
        }
        seeds = refined
        labels = _assign_voronoi(coords, seeds)

    substations: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    demands = []

    for j in range(k):
        mask = labels == j
        dem = float(loads[mask].sum()) if np.any(mask) else 0.0
        demands.append(dem)
        n_loads = int(np.sum(mask))
        # Radio = distancia máxima carga→SE en la celda
        radius_km = 0.0
        if np.any(mask):
            for i in np.where(mask)[0]:
                radius_km = max(
                    radius_km,
                    _haversine_km(seeds[j, 0], seeds[j, 1], coords[i, 0], coords[i, 1]),
                )
        # Área aproximada círculo
        area_km2 = math.pi * radius_km**2
        cap_mva = dem * reserve
        se = {
            "element": f"SE_prop_{j + 1}",
            "class": "substation_proposed",
            "type": "voronoi_site",
            "lat": float(seeds[j, 0]),
            "lon": float(seeds[j, 1]),
            "demand_mw": dem,
            "n_loads": n_loads,
            "radius_km": radius_km,
            "area_km2": area_km2,
            "suggested_tr_mva": cap_mva,
            "reserve_factor": reserve,
        }
        substations.append(se)
        records.append(se)

    for i, p in enumerate(points):
        records.append(
            {
                "element": p["name"],
                "class": "load_point",
                "type": "siting_input",
                "lat": p["lat"],
                "lon": p["lon"],
                "p_mw": p["p_mw"],
                "cell": int(labels[i]),
                "density_weight": float(dens_w[i]),
                "source": p["source"],
            }
        )

    mean_d = float(np.mean(demands)) if demands else 0.0
    if mean_d > 1e-9:
        imbalance_pct = float(100.0 * np.std(demands) / mean_d)
    else:
        imbalance_pct = 0.0

    violations: list[str] = []
    if imbalance_pct > 40.0:
        violations.append(f"desbalance de demanda entre celdas alto: {imbalance_pct:.1f}%")

    # Export geo
    geo_info: dict[str, Any] = {}
    try:
        from flujos.geo import export_siting_geography

        geo_info = export_siting_geography(substations, points, labels.tolist())
    except Exception as exc:
        geo_info = {"error": str(exc)}

    result["records"] = records
    result["violations"] = violations
    result["substations"] = substations
    result["geo"] = geo_info
    result["ok"] = True
    result["status"] = StudyStatus.SUCCESS.value
    result["summary"] = {
        "n_points": len(points),
        "k": k,
        "source": source,
        "data_complete": True,
        "total_demand_mw": float(loads.sum()),
        "imbalance_pct": imbalance_pct,
        "demands_mw": demands,
        "reserve_factor": reserve,
        "n_violations": len(violations),
        "method": "weighted_voronoi_lloyd" if pso_info is None else "weighted_voronoi_lloyd_pso",
        "pso_refine": pso_info,
    }
    result["coverage"] = {
        "points_required": k,
        "points_available": len(points),
        "ratio": 1.0,
    }
    result["data_quality"] = {
        "complete": True,
        "records_total": len(records),
        "records_valid": len(records),
        "records_missing": 0,
    }
    return result
