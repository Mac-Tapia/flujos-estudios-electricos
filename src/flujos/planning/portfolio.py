"""Cartera multianual con presupuesto, dependencias e incompatibilidades."""

from __future__ import annotations

from typing import Any, Iterable, Mapping


def optimize_portfolio(
    projects: Iterable[Mapping[str, Any]], *, budgets: Mapping[int, float]
) -> dict[str, Any]:
    rows = [dict(row) for row in projects]
    selected: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    selected_codes: set[str] = set()
    remaining = {int(year): float(value) for year, value in budgets.items()}
    rows.sort(
        key=lambda row: (
            -float(row.get("priority_score") or 0),
            int(row.get("necessary_year") or 9999),
            str(row.get("code")),
        )
    )
    for row in rows:
        year, code = int(row.get("year") or 0), str(row.get("code") or "")
        cost = float(row.get("capex") or 0)
        dependencies = set(row.get("dependencies") or [])
        incompatibilities = set(row.get("incompatibilities") or [])
        reasons = []
        if year not in remaining or cost > remaining.get(year, 0):
            reasons.append("annual_budget")
        if not dependencies.issubset(selected_codes):
            reasons.append("dependencies")
        if incompatibilities & selected_codes:
            reasons.append("incompatibility")
        if (
            row.get("technical_validation_complete") is not True
            or row.get("economic_evaluation_complete") is not True
        ):
            reasons.append("gates")
        if reasons:
            rejected.append({**row, "reasons": reasons})
            continue
        selected.append(row)
        selected_codes.add(code)
        remaining[year] -= cost
    return {
        "status": "complete" if selected else "incomplete",
        "selected": selected,
        "rejected": rejected,
        "remaining_budget": remaining,
        "is_portfolio": True,
    }
