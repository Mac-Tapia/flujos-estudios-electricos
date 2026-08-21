"""Restricciones comunes; ningún incumplimiento se compensa con otro objetivo."""

from __future__ import annotations

from typing import Any, Mapping


def evaluate_constraints(
    values: Mapping[str, Any], required_true: tuple[str, ...], required_values: tuple[str, ...] = ()
) -> dict[str, Any]:
    missing = [key for key in required_values if values.get(key) is None]
    failed = [key for key in required_true if values.get(key) is not True]
    return {
        "feasible": not missing and not failed,
        "missing": missing,
        "failed": failed,
        "active": [key for key in required_true if values.get(key) is True],
    }
