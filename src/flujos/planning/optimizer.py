"""Utilidades deterministas de Pareto y compromiso multicriterio."""

from __future__ import annotations

from typing import Any, Iterable, Mapping


def pareto_front(
    rows: Iterable[Mapping[str, Any]], objective_keys: tuple[str, ...]
) -> list[dict[str, Any]]:
    values = [dict(row) for row in rows]
    return [
        row
        for row in values
        if not any(
            all(float(other[key]) <= float(row[key]) for key in objective_keys)
            and any(float(other[key]) < float(row[key]) for key in objective_keys)
            for other in values
        )
    ]


def weighted_compromise(
    rows: Iterable[Mapping[str, Any]], weights: Mapping[str, float]
) -> dict[str, Any] | None:
    values = [dict(row) for row in rows]
    if not values:
        return None
    if abs(sum(weights.values()) - 1.0) > 1e-9:
        raise ValueError("Los pesos deben sumar 1")
    ranges = {
        key: (min(float(row[key]) for row in values), max(float(row[key]) for row in values))
        for key in weights
    }
    for row in values:
        row["compromise_score"] = sum(
            weights[key] * ((float(row[key]) - lo) / (hi - lo) if hi > lo else 0)
            for key, (lo, hi) in ranges.items()
        )
    return min(
        values,
        key=lambda row: (row["compromise_score"], str(row.get("code") or row.get("element") or "")),
    )
