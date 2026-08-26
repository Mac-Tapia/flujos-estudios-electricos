"""Art. 15: caminos normativos independientes de priorización."""

from __future__ import annotations

from typing import Any, Iterable, Mapping

UNIT_COST_METRICS = ("cost_per_kw", "cost_per_kwh", "cost_per_user", "cost_per_km")
COMPLEMENTARY_CRITERIA = ("demand_growth", "quality_deficiency", "end_of_life", "condition")


def _eligible(project: Mapping[str, Any]) -> bool:
    technical = project.get("technical_evaluation") or {}
    economic = project.get("economic_evaluation") or {}
    return (
        technical.get("technically_feasible") is True
        and economic.get("status") == "complete"
        and economic.get("profitability_acceptable") is True
    )


def prioritize_projects(
    projects: Iterable[Mapping[str, Any]],
    *,
    budgets: Mapping[int, float],
    weights: Mapping[str, float] | None = None,
    method: str | None = None,
    unit_cost_metric: str = "cost_per_kw",
) -> dict[str, Any]:
    """Sin pesos aplica 15.2; con pesos explícitos aplica 15.3."""
    selected_method = method or ("15.3" if weights is not None else "15.2")
    if selected_method not in {"15.2", "15.3"}:
        return {
            "status": "invalid",
            "selected": [],
            "rejected": [],
            "errors": ["method must be 15.2 or 15.3"],
        }
    if unit_cost_metric not in UNIT_COST_METRICS:
        return {
            "status": "invalid",
            "selected": [],
            "rejected": [],
            "errors": ["invalid unit_cost_metric"],
        }
    if selected_method == "15.3":
        if weights is None:
            return {
                "status": "incomplete",
                "selected": [],
                "rejected": [],
                "errors": ["Art. 15.3 requires explicit weights"],
            }
        missing = sorted(set(COMPLEMENTARY_CRITERIA) - set(weights))
        extra = sorted(set(weights) - set(COMPLEMENTARY_CRITERIA))
        if (
            missing
            or extra
            or abs(sum(float(weights[key]) for key in COMPLEMENTARY_CRITERIA) - 1) > 1e-6
        ):
            return {
                "status": "invalid",
                "selected": [],
                "rejected": [],
                "errors": [
                    "Art. 15.3 weights must contain only complementary criteria and sum to 1"
                ],
                "missing_weights": missing,
                "extra_weights": extra,
            }

    eligible: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for source in projects:
        project = dict(source)
        if not _eligible(project):
            rejected.append(
                {**project, "selection_reason": "technical_or_profitability_gate_failed"}
            )
            continue
        if selected_method == "15.2":
            value = (
                (project.get("economic_evaluation") or {}).get("metrics", {}).get(unit_cost_metric)
            )
            if not isinstance(value, (int, float)):
                rejected.append({**project, "selection_reason": f"missing_{unit_cost_metric}"})
                continue
            project["priority_value"] = float(value)
            project["score_components"] = {unit_cost_metric: float(value)}
        else:
            criteria = project.get("priority_criteria") or {}
            missing_values = [
                key
                for key in COMPLEMENTARY_CRITERIA
                if not isinstance(criteria.get(key), (int, float))
            ]
            if missing_values:
                rejected.append(
                    {
                        **project,
                        "selection_reason": "missing_complementary_criteria",
                        "missing_criteria": missing_values,
                    }
                )
                continue
            assert weights is not None
            score = sum(
                float(weights[key]) * float(criteria[key]) for key in COMPLEMENTARY_CRITERIA
            )
            project["priority_value"] = score
            project["score_components"] = {
                key: float(criteria[key]) for key in COMPLEMENTARY_CRITERIA
            }
        eligible.append(project)

    direction = -1 if selected_method == "15.3" else 1
    eligible.sort(key=lambda row: (direction * row["priority_value"], str(row.get("code") or "")))
    selected: list[dict[str, Any]] = []
    spent = {int(year): 0.0 for year in budgets}
    for project in eligible:
        year = int(project["horizon_year"])
        capex = float(project["economic_evaluation"]["metrics"]["investment_cost"])
        if year not in spent or spent[year] + capex > float(budgets[year]):
            rejected.append({**project, "selection_reason": "annual_budget_exceeded"})
            continue
        spent[year] += capex
        reason = f"Art. {selected_method}: " + (
            f"menor {unit_cost_metric}"
            if selected_method == "15.2"
            else "mayor puntuación complementaria con pesos declarados"
        )
        selected.append({**project, "selection_reason": reason})
    return {
        "status": "complete",
        "method": selected_method,
        "selected": selected,
        "rejected": rejected,
        "spent_by_year": spent,
        "budget_by_year": dict(budgets),
        "weights": dict(weights) if weights is not None else None,
        "unit_cost_metric": unit_cost_metric if selected_method == "15.2" else None,
    }
