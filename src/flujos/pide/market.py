"""Art. 7: evolución, proyección a 20 años y mapas de densidad de carga."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Iterable

import numpy as np

from .contracts import LoadPoint, MarketRecord

DENSITY_CLASSES = (
    (4.0, math.inf, "muy_alta", "rojo"),
    (2.5, 4.0, "alta_1", "anaranjado"),
    (1.5, 2.5, "alta_2", "azul"),
    (0.25, 1.5, "media", "verde"),
    (0.0, 0.25, "baja", "amarillo"),
)


def _fit_series(years: np.ndarray, values: np.ndarray) -> tuple[str, np.ndarray, dict[str, float]]:
    """Elige tendencia lineal o log-lineal por menor RMSE in-sample."""
    x = years - years.min()
    linear = np.polyfit(x, values, 1)
    pred_linear = np.polyval(linear, x)
    rmse_linear = float(np.sqrt(np.mean((values - pred_linear) ** 2)))
    candidates = [("linear", linear, rmse_linear)]
    if np.all(values > 0):
        log_coef = np.polyfit(x, np.log(values), 1)
        pred_log = np.exp(np.polyval(log_coef, x))
        rmse_log = float(np.sqrt(np.mean((values - pred_log) ** 2)))
        candidates.append(("log_linear", log_coef, rmse_log))
    method, coef, rmse = min(candidates, key=lambda item: item[2])
    mean = float(np.mean(values))
    return method, coef, {"rmse": rmse, "normalized_rmse": rmse / mean if mean else 0.0}


def _predict(method: str, coef: np.ndarray, x: float) -> float:
    raw = np.polyval(coef, x)
    value = math.exp(float(raw)) if method == "log_linear" else float(raw)
    return max(0.0, value)


def project_market(
    records: Iterable[MarketRecord], *, base_year: int, horizon_years: int = 20
) -> dict[str, Any]:
    """Proyecta cada sistema/nivel/sector/mercado para todos los años 01-20."""
    grouped: dict[tuple[str, str, str, str], list[MarketRecord]] = defaultdict(list)
    for record in records:
        grouped[
            (
                record.system_code,
                record.voltage_level,
                record.consumption_sector,
                record.market_type,
            )
        ].append(record)

    rows: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []
    warnings: list[str] = []
    for key, group in sorted(grouped.items()):
        ordered = sorted(group, key=lambda item: item.year)
        if len(ordered) < 3:
            warnings.append(f"serie_insuficiente:{'/'.join(key)}")
            continue
        years = np.array([r.year for r in ordered], dtype=float)
        energy = np.array([r.energy_mwh for r in ordered], dtype=float)
        demand = np.array([r.maximum_demand_mw for r in ordered], dtype=float)
        e_method, e_coef, e_quality = _fit_series(years, energy)
        d_method, d_coef, d_quality = _fit_series(years, demand)
        origin = float(years.min())
        previous_energy = next(
            (r.energy_mwh for r in reversed(ordered) if r.year == base_year), energy[-1]
        )
        previous_demand = next(
            (r.maximum_demand_mw for r in reversed(ordered) if r.year == base_year), demand[-1]
        )
        for offset in range(0, horizon_years + 1):
            year = base_year + offset
            e_value = _predict(e_method, e_coef, year - origin)
            d_value = _predict(d_method, d_coef, year - origin)
            rows.append(
                {
                    "system_code": key[0],
                    "voltage_level": key[1],
                    "consumption_sector": key[2],
                    "market_type": key[3],
                    "horizon_year": offset,
                    "calendar_year": year,
                    "energy_mwh": e_value,
                    "maximum_demand_mw": d_value,
                    "energy_growth_rate": None
                    if offset == 0 or previous_energy == 0
                    else e_value / previous_energy - 1,
                    "demand_growth_rate": None
                    if offset == 0 or previous_demand == 0
                    else d_value / previous_demand - 1,
                    "load_factor": e_value / (d_value * 8760) if d_value else None,
                }
            )
            previous_energy, previous_demand = e_value, d_value
        models.append(
            {
                "series": {
                    "system_code": key[0],
                    "voltage_level": key[1],
                    "sector": key[2],
                    "market_type": key[3],
                },
                "energy_method": e_method,
                "demand_method": d_method,
                "energy_quality": e_quality,
                "demand_quality": d_quality,
                "observations": len(ordered),
                "source_years": [int(year) for year in years],
            }
        )
    return {
        "status": "complete" if rows and not warnings else "incomplete",
        "horizon_years": horizon_years,
        "records": rows,
        "models": models,
        "warnings": warnings,
        "method": "best in-sample RMSE between linear and log-linear; no absent data imputation",
    }


def density_class(density_mw_km2: float) -> dict[str, Any]:
    for lower, upper, label, color in DENSITY_CLASSES:
        if lower <= density_mw_km2 < upper:
            return {"class": label, "color": color}
    return {"class": "invalid", "color": None}


def build_load_density_grids(
    points: Iterable[LoadPoint],
    *,
    cell_sizes_m: tuple[int, ...] = (1000, 500, 250),
    demand_multiplier: float = 1.0,
) -> dict[str, Any]:
    """Agrupa demanda en cuadrículas WGS84/UTM alineadas a múltiplos del tamaño."""
    source = list(points)
    errors = sorted({error for point in source for error in point.errors()})
    crs = {(point.utm_zone, point.hemisphere.upper()) for point in source}
    if len(crs) > 1:
        errors.append("mixed_utm_crs")
    grids: dict[str, list[dict[str, Any]]] = {}
    for size in cell_sizes_m:
        cells: dict[tuple[int, int, str], dict[str, Any]] = {}
        for point in source:
            x0 = math.floor(point.easting_m / size) * size
            y0 = math.floor(point.northing_m / size) * size
            key = (x0, y0, point.system_code)
            cell = cells.setdefault(
                key,
                {
                    "system_code": point.system_code,
                    "easting_min_m": x0,
                    "northing_min_m": y0,
                    "cell_size_m": size,
                    "distributed_demand_mw": 0.0,
                    "concentrated_demand_mw": 0.0,
                    "public_lighting_demand_mw": 0.0,
                    "load_points": 0,
                },
            )
            demand = point.demand_mw * demand_multiplier
            target = "concentrated_demand_mw" if point.concentrated else "distributed_demand_mw"
            cell[target] += demand
            if point.is_public_lighting:
                cell["public_lighting_demand_mw"] += demand
            cell["load_points"] += 1
        output: list[dict[str, Any]] = []
        area_km2 = (size / 1000) ** 2
        for cell in cells.values():
            total = cell["distributed_demand_mw"] + cell["concentrated_demand_mw"]
            density = total / area_km2
            output.append(
                {
                    **cell,
                    "total_demand_mw": total,
                    "density_mw_km2": density,
                    **density_class(density),
                }
            )
        grids[str(size)] = sorted(
            output,
            key=lambda row: (row["system_code"], row["easting_min_m"], row["northing_min_m"]),
        )
    return {
        "status": "complete" if source and not errors else "incomplete",
        "crs": {
            "datum": "WGS84",
            "coordinate_system": "UTM",
            "zone": next(iter(crs))[0] if len(crs) == 1 else None,
            "hemisphere": next(iter(crs))[1] if len(crs) == 1 else None,
        },
        "grids": grids,
        "errors": sorted(set(errors)),
        "point_count": len(source),
        "public_lighting_factors": {"load_factor": 0.5, "coincidence_factor": 1.0},
    }
