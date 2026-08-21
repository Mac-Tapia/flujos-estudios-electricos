"""Evaluación económica trazable con VAN, B/C y costo anual equivalente."""

from __future__ import annotations

from typing import Any, Mapping


def economic_gate(data: Mapping[str, Any]) -> dict[str, Any]:
    required = (
        "capex",
        "annual_opex",
        "annual_benefit",
        "life_years",
        "discount_rate",
        "currency",
        "base_year",
        "price_source",
    )
    missing = [key for key in required if data.get(key) is None or data.get(key) == ""]
    if missing:
        return {"status": "incomplete", "economic_evaluation_complete": False, "missing": missing}
    capex, opex, benefit = (
        float(data["capex"]),
        float(data["annual_opex"]),
        float(data["annual_benefit"]),
    )
    years, rate = int(data["life_years"]), float(data["discount_rate"])
    factor = years if rate == 0 else (1 - (1 + rate) ** -years) / rate
    pv_cost = capex + opex * factor
    pv_benefit = benefit * factor
    return {
        "status": "complete",
        "economic_evaluation_complete": True,
        "npv": pv_benefit - pv_cost,
        "benefit_cost_ratio": pv_benefit / pv_cost if pv_cost else None,
        "equivalent_annual_cost": capex / factor + opex,
        "currency": data["currency"],
        "base_year": data["base_year"],
        "price_source": data["price_source"],
    }
