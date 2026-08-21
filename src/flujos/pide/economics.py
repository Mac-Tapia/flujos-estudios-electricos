"""Art. 14: costos eficientes, anualidad, VAN, TIR e indicadores unitarios."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

COST_COMPONENTS = (
    "linea_primaria",
    "red_primaria",
    "reforzamiento_lp_rp",
    "proteccion_seccionamiento",
    "subestaciones_distribucion",
    "red_secundaria_sp",
    "red_secundaria_ap",
    "equipos_alumbrado_publico",
    "conexiones_ser",
)
DIRECT_INDIRECT_ITEMS = (
    "materials",
    "stock",
    "labor",
    "transport_equipment",
    "engineering",
    "general_expenses",
    "intercalary_interest",
)
PIDE_ECONOMIC_LIFE_YEARS = 30
LCE_ART_79_DISCOUNT_RATE = 0.12


def _irr(cashflows: Sequence[float]) -> float | None:
    """TIR por bisección; devuelve None si no existe cambio de signo."""
    if not cashflows or not (any(v < 0 for v in cashflows) and any(v > 0 for v in cashflows)):
        return None

    def npv(rate: float) -> float:
        return sum(value / ((1 + rate) ** year) for year, value in enumerate(cashflows))

    lo, hi = -0.9999, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    while f_lo * f_hi > 0 and hi < 1_000_000:
        hi *= 10
        f_hi = npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-8:
            return mid
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def evaluate_pide_economics(data: Mapping[str, Any]) -> dict[str, Any]:
    missing: list[str] = []
    components = data.get("cost_components")
    breakdown = data.get("direct_indirect_breakdown")
    if not isinstance(components, Mapping):
        components = {}
    if not isinstance(breakdown, Mapping):
        breakdown = {}
    for key in COST_COMPONENTS:
        if key not in components:
            missing.append(f"cost_components.{key}")
    for key in DIRECT_INDIRECT_ITEMS:
        if key not in breakdown:
            missing.append(f"direct_indirect_breakdown.{key}")
    required = (
        "currency",
        "price_base_year",
        "cost_source",
        "unit_cost_source_period",
        "annual_om",
        "annual_loss_cost",
        "annual_quality_cost",
        "annual_benefit",
        "discount_rate",
    )
    for key in required:
        if data.get(key) in (None, ""):
            missing.append(key)
    horizon = data.get("life_years")
    if horizon != PIDE_ECONOMIC_LIFE_YEARS:
        missing.append("life_years_30")
    if data.get("discount_rate") is not None and not math.isclose(
        float(data["discount_rate"]), LCE_ART_79_DISCOUNT_RATE, abs_tol=1e-12
    ):
        invalid = ["discount_rate_art_79_lce"]
    else:
        invalid = []
    numeric_values = list(components.values()) + list(breakdown.values())
    if any(
        not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0
        for v in numeric_values
    ):
        invalid.append("cost_values")
    if missing or invalid:
        return {
            "status": "invalid" if invalid else "incomplete",
            "complete": False,
            "missing_fields": sorted(set(missing)),
            "invalid_fields": invalid,
            "metrics": {},
        }
    capex_components = sum(float(v) for v in components.values())
    capex_breakdown = sum(float(v) for v in breakdown.values())
    reconciliation_error = capex_components - capex_breakdown
    if abs(reconciliation_error) > max(1.0, capex_components) * 0.01:
        return {
            "status": "invalid",
            "complete": False,
            "missing_fields": [],
            "invalid_fields": ["cost_reconciliation"],
            "reconciliation_error": reconciliation_error,
            "metrics": {},
        }
    rate = float(data["discount_rate"])
    annual_om = float(data["annual_om"])
    annual_loss = float(data["annual_loss_cost"])
    annual_quality = float(data["annual_quality_cost"])
    annual_benefit = float(data["annual_benefit"])
    factor = (1 - (1 + rate) ** -PIDE_ECONOMIC_LIFE_YEARS) / rate
    capital_recovery_factor = 1 / factor
    annualized_investment = capex_components * capital_recovery_factor
    annual_cost = annualized_investment + annual_om + annual_loss + annual_quality
    cashflows = [-capex_components] + [
        annual_benefit - annual_om - annual_loss - annual_quality
    ] * PIDE_ECONOMIC_LIFE_YEARS
    npv = float(sum(value / ((1 + rate) ** year) for year, value in enumerate(cashflows)))
    users = float(data.get("users") or 0)
    demand_kw = float(data.get("demand_kw") or 0)
    energy_kwh = float(data.get("energy_kwh") or 0)
    network_km = float(data.get("network_km") or 0)

    def ratio(denominator: float) -> float | None:
        return capex_components / denominator if denominator > 0 else None

    irr = _irr(cashflows)
    pv_benefits = annual_benefit * factor
    pv_recurring_costs = (annual_om + annual_loss + annual_quality) * factor
    benefit_cost_ratio = (
        pv_benefits / (capex_components + pv_recurring_costs)
        if capex_components + pv_recurring_costs > 0
        else None
    )
    return {
        "status": "complete",
        "complete": True,
        "missing_fields": [],
        "invalid_fields": [],
        "metrics": {
            "investment_cost": capex_components,
            "annualized_investment": annualized_investment,
            "annual_om": annual_om,
            "annual_loss_cost": annual_loss,
            "annual_quality_cost": annual_quality,
            "annual_cost": annual_cost,
            "net_present_value": npv,
            "internal_rate_of_return": irr,
            "benefit_cost_ratio": benefit_cost_ratio,
            "cost_per_kw": ratio(demand_kw),
            "cost_per_kwh": ratio(energy_kwh),
            "cost_per_user": ratio(users),
            "cost_per_km": ratio(network_km),
        },
        "cost_components": dict(components),
        "direct_indirect_breakdown": dict(breakdown),
        "method": {
            "life_years": PIDE_ECONOMIC_LIFE_YEARS,
            "discount_rate": rate,
            "discount_rate_basis": "Art. 79 LCE / numeral 4.2 PIDE",
            "costs_include_igv": False,
            "cash_flow_timing": "end_of_year",
        },
        "profitability_acceptable": npv >= 0
        and benefit_cost_ratio is not None
        and benefit_cost_ratio >= 1
        and irr is not None
        and irr >= rate,
    }
