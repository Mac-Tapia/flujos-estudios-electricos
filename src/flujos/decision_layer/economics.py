"""Evaluación económica auditable para candidatos PIDE/PIT.

Este módulo separa dos conceptos que no deben confundirse:

* ``investment_proxy``: puntuación adimensional usada únicamente para explorar
  soluciones en los optimizadores existentes.
* evaluación monetaria: flujo descontado construido solo con importes, moneda,
  año base y fuentes declaradas por el usuario.

La ausencia de datos nunca se sustituye por costos típicos ni por el proxy.
"""

from __future__ import annotations

import csv
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence

EconomicStatus = Literal["complete", "incomplete", "invalid"]

ECONOMIC_INPUT_FIELDS = (
    "capex",
    "annual_opex",
    "currency",
    "price_base_year",
    "horizon_years",
    "discount_rate",
    "annual_other_benefit",
    "annual_ens_avoided_mwh",
    "ens_value_per_mwh",
    "cost_source",
    "benefit_source",
)

CATALOG_REQUIRED_COLUMNS = ("element", "action")
CATALOG_COLUMNS = (
    "project_id",
    *CATALOG_REQUIRED_COLUMNS,
    *ECONOMIC_INPUT_FIELDS,
    "notes",
)


@dataclass(frozen=True)
class EconomicInputs:
    """Entradas monetarias; ``None`` significa dato no proporcionado.

    ``discount_rate`` se expresa como fracción (0.10 = 10 %) y los flujos
    anuales se consideran al final de cada año. ``annual_other_benefit`` puede
    representar beneficios monetizados distintos de ENS. El beneficio por ENS
    se calcula solo cuando se proporcionan ambos factores.
    """

    capex: float | None = None
    annual_opex: float | None = None
    currency: str | None = None
    price_base_year: int | None = None
    horizon_years: int | None = None
    discount_rate: float | None = None
    annual_other_benefit: float | None = None
    annual_ens_avoided_mwh: float | None = None
    ens_value_per_mwh: float | None = None
    cost_source: str | None = None
    benefit_source: str | None = None


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _optional_text(value: Any) -> str | None:
    if _missing(value):
        return None
    return str(value).strip()


def _optional_float(value: Any, field: str) -> float | None:
    if _missing(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field}: un booleano no es un importe válido")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field}: se esperaba un número") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field}: debe ser finito")
    return number


def _optional_int(value: Any, field: str) -> int | None:
    number = _optional_float(value, field)
    if number is None:
        return None
    if not number.is_integer():
        raise ValueError(f"{field}: se esperaba un entero")
    return int(number)


def economic_inputs_from_mapping(data: Mapping[str, Any]) -> EconomicInputs:
    """Normaliza una fila CSV/dict sin completar campos ausentes."""
    return EconomicInputs(
        capex=_optional_float(data.get("capex"), "capex"),
        annual_opex=_optional_float(data.get("annual_opex"), "annual_opex"),
        currency=_optional_text(data.get("currency")),
        price_base_year=_optional_int(data.get("price_base_year"), "price_base_year"),
        horizon_years=_optional_int(data.get("horizon_years"), "horizon_years"),
        discount_rate=_optional_float(data.get("discount_rate"), "discount_rate"),
        annual_other_benefit=_optional_float(
            data.get("annual_other_benefit"), "annual_other_benefit"
        ),
        annual_ens_avoided_mwh=_optional_float(
            data.get("annual_ens_avoided_mwh"), "annual_ens_avoided_mwh"
        ),
        ens_value_per_mwh=_optional_float(
            data.get("ens_value_per_mwh"), "ens_value_per_mwh"
        ),
        cost_source=_optional_text(data.get("cost_source")),
        benefit_source=_optional_text(data.get("benefit_source")),
    )


def _invalid_result(data: Mapping[str, Any], message: str) -> dict[str, Any]:
    field = message.split(":", 1)[0]
    return {
        "status": "invalid",
        "investment_ready": False,
        "missing_fields": [],
        "invalid_fields": [field],
        "errors": [message],
        "inputs": {key: data.get(key) for key in ECONOMIC_INPUT_FIELDS},
        "metrics": _empty_metrics(),
        "method": _method_metadata(),
    }


def _empty_metrics() -> dict[str, float | None]:
    return {
        "annuity_factor": None,
        "annual_ens_benefit": None,
        "annual_total_benefit": None,
        "present_value_capex": None,
        "present_value_opex": None,
        "present_value_costs": None,
        "present_value_benefits": None,
        "net_present_value": None,
        "benefit_cost_ratio": None,
    }


def _method_metadata() -> dict[str, Any]:
    return {
        "cash_flow_timing": "end_of_year",
        "discount_rate_unit": "fraction",
        "npv_formula": "-CAPEX + PV(annual benefits - annual OPEX)",
        "proxy_used_as_money": False,
    }


def _validate(inputs: EconomicInputs) -> list[str]:
    errors: list[str] = []
    nonnegative = {
        "capex": inputs.capex,
        "annual_opex": inputs.annual_opex,
        "annual_other_benefit": inputs.annual_other_benefit,
        "annual_ens_avoided_mwh": inputs.annual_ens_avoided_mwh,
        "ens_value_per_mwh": inputs.ens_value_per_mwh,
    }
    for field, value in nonnegative.items():
        if value is not None and value < 0:
            errors.append(f"{field}: no puede ser negativo")
    if inputs.horizon_years is not None and inputs.horizon_years <= 0:
        errors.append("horizon_years: debe ser mayor que cero")
    if inputs.price_base_year is not None and inputs.price_base_year <= 0:
        errors.append("price_base_year: debe ser mayor que cero")
    if inputs.discount_rate is not None and inputs.discount_rate <= -1.0:
        errors.append("discount_rate: debe ser mayor que -1")
    return errors


def _missing_fields(inputs: EconomicInputs) -> list[str]:
    missing: list[str] = []
    required = {
        "capex": inputs.capex,
        "annual_opex": inputs.annual_opex,
        "currency": inputs.currency,
        "price_base_year": inputs.price_base_year,
        "horizon_years": inputs.horizon_years,
        "discount_rate": inputs.discount_rate,
        "cost_source": inputs.cost_source,
    }
    missing.extend(field for field, value in required.items() if _missing(value))

    ens_amount = inputs.annual_ens_avoided_mwh
    ens_value = inputs.ens_value_per_mwh
    if ens_amount is not None and ens_value is None:
        missing.append("ens_value_per_mwh")
    if ens_value is not None and ens_amount is None:
        missing.append("annual_ens_avoided_mwh")

    has_complete_ens = ens_amount is not None and ens_value is not None
    has_other_benefit = inputs.annual_other_benefit is not None
    if not (has_complete_ens or has_other_benefit):
        missing.append("annual_other_benefit_or_ens_pair")
    if _missing(inputs.benefit_source):
        missing.append("benefit_source")
    return sorted(set(missing))


def evaluate_economics(
    data: EconomicInputs | Mapping[str, Any],
) -> dict[str, Any]:
    """Calcula PV/VAN y determina si la evidencia permite decisión de inversión.

    ``complete`` significa que todos los importes y sus fuentes son explícitos.
    ``incomplete`` conserva los cálculos parciales posibles, pero bloquea la
    recomendación de inversión. ``invalid`` indica entradas contradictorias o
    fuera de dominio.
    """
    raw = asdict(data) if isinstance(data, EconomicInputs) else data
    try:
        inputs = economic_inputs_from_mapping(raw)
    except ValueError as exc:
        return _invalid_result(raw, str(exc))

    errors = _validate(inputs)
    missing = _missing_fields(inputs)
    invalid_fields = sorted({error.split(":", 1)[0] for error in errors})
    metrics = _empty_metrics()

    financial_core = (
        inputs.capex is not None
        and inputs.annual_opex is not None
        and inputs.horizon_years is not None
        and inputs.horizon_years > 0
        and inputs.discount_rate is not None
        and inputs.discount_rate > -1.0
        and not errors
    )
    ens_pair_complete = (
        inputs.annual_ens_avoided_mwh is not None
        and inputs.ens_value_per_mwh is not None
    )
    ens_pair_partial = (inputs.annual_ens_avoided_mwh is None) != (
        inputs.ens_value_per_mwh is None
    )
    has_benefit_amount = inputs.annual_other_benefit is not None or ens_pair_complete

    if financial_core:
        rate = inputs.discount_rate
        horizon = inputs.horizon_years
        assert rate is not None and horizon is not None
        if rate == 0:
            annuity_factor = float(horizon)
        else:
            annuity_factor = (1.0 - (1.0 + rate) ** (-horizon)) / rate
        assert inputs.capex is not None and inputs.annual_opex is not None
        pv_opex = inputs.annual_opex * annuity_factor
        metrics.update(
            {
                "annuity_factor": annuity_factor,
                "present_value_capex": inputs.capex,
                "present_value_opex": pv_opex,
                "present_value_costs": inputs.capex + pv_opex,
            }
        )

        if has_benefit_amount and not ens_pair_partial:
            ens_benefit = (
                inputs.annual_ens_avoided_mwh * inputs.ens_value_per_mwh
                if ens_pair_complete
                and inputs.annual_ens_avoided_mwh is not None
                and inputs.ens_value_per_mwh is not None
                else 0.0
            )
            annual_total = (inputs.annual_other_benefit or 0.0) + ens_benefit
            pv_benefits = annual_total * annuity_factor
            pv_costs = inputs.capex + pv_opex
            metrics.update(
                {
                    "annual_ens_benefit": ens_benefit if ens_pair_complete else None,
                    "annual_total_benefit": annual_total,
                    "present_value_benefits": pv_benefits,
                    "net_present_value": pv_benefits - pv_costs,
                    "benefit_cost_ratio": (
                        pv_benefits / pv_costs if pv_costs > 0 else None
                    ),
                }
            )

    status: EconomicStatus
    if errors:
        status = "invalid"
    elif missing:
        status = "incomplete"
    else:
        status = "complete"

    normalized = asdict(inputs)
    if inputs.currency is not None:
        normalized["currency"] = inputs.currency.upper()
    return {
        "status": status,
        "investment_ready": status == "complete",
        "missing_fields": missing,
        "invalid_fields": invalid_fields,
        "errors": errors,
        "inputs": normalized,
        "metrics": metrics,
        "method": _method_metadata(),
        "evidence": {
            "cost_source": inputs.cost_source,
            "benefit_source": inputs.benefit_source,
            "price_base_year": inputs.price_base_year,
        },
    }


def _economic_mapping(candidate: Mapping[str, Any]) -> Mapping[str, Any]:
    nested = candidate.get("economic_inputs")
    if isinstance(nested, Mapping):
        return nested
    return candidate


def assess_investment_readiness(candidate: Mapping[str, Any]) -> dict[str, Any]:
    """Gate PIDE/PIT que jamás interpreta el proxy como importe monetario."""
    evaluation = evaluate_economics(_economic_mapping(candidate))
    legacy_proxy = candidate.get(
        "optimization_cost_proxy", candidate.get("investment_proxy")
    )
    return {
        "status": evaluation["status"],
        "ready": evaluation["investment_ready"],
        "missing_fields": evaluation["missing_fields"],
        "invalid_fields": evaluation["invalid_fields"],
        "optimization_proxy": {
            "value": legacy_proxy,
            "unit": "dimensionless",
            "is_monetary": False,
            "eligible_for_financial_metrics": False,
        },
    }


def attach_economic_readiness(candidate: Mapping[str, Any]) -> dict[str, Any]:
    """Devuelve una copia con evaluación y gate de inversión serializables."""
    result = dict(candidate)
    legacy_proxy = candidate.get("investment_proxy")
    if "optimization_cost_proxy" not in result and legacy_proxy is not None:
        result["optimization_cost_proxy"] = legacy_proxy
    result["economic_evaluation"] = evaluate_economics(_economic_mapping(candidate))
    result["investment_readiness"] = assess_investment_readiness(candidate)
    return result


def summarize_investment_readiness(
    candidates: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Resume el gate de un portafolio sin sumar monedas o años incompatibles."""
    assessments = [assess_investment_readiness(candidate) for candidate in candidates]
    counts = {status: 0 for status in ("complete", "incomplete", "invalid")}
    for assessment in assessments:
        counts[str(assessment["status"])] += 1
    if not assessments:
        status: EconomicStatus = "incomplete"
    elif counts["invalid"]:
        status = "invalid"
    elif counts["incomplete"]:
        status = "incomplete"
    else:
        status = "complete"
    return {
        "status": status,
        "ready": status == "complete",
        "n_actions": len(assessments),
        "counts": counts,
        "missing_fields": sorted(
            {
                field
                for assessment in assessments
                for field in assessment["missing_fields"]
            }
        )
        if assessments
        else ["actions"],
        "monetary_aggregation_performed": False,
        "note": (
            "No se agregan importes automáticamente: primero deben verificarse "
            "moneda, año base y fuentes de cada acción."
        ),
    }


def load_economic_catalog(path: str | Path) -> list[dict[str, Any]]:
    """Lee el catálogo CSV y rechaza claves duplicadas o columnas incompletas."""
    catalog_path = Path(path)
    with catalog_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = tuple(reader.fieldnames or ())
        missing_columns = [c for c in CATALOG_REQUIRED_COLUMNS if c not in columns]
        if missing_columns:
            raise ValueError(
                "Catálogo económico sin columnas obligatorias: "
                + ", ".join(missing_columns)
            )
        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for line_number, row in enumerate(reader, start=2):
            if not any(_optional_text(value) for value in row.values()):
                continue
            element = _optional_text(row.get("element"))
            action = _optional_text(row.get("action"))
            if not element or not action:
                raise ValueError(
                    f"Fila {line_number}: element y action son obligatorios"
                )
            key = (element, action)
            if key in seen:
                raise ValueError(
                    f"Fila {line_number}: clave económica duplicada {element}|{action}"
                )
            seen.add(key)
            economic_inputs = economic_inputs_from_mapping(row)
            rows.append(
                {
                    "project_id": _optional_text(row.get("project_id")),
                    "element": element,
                    "action": action,
                    "economic_inputs": asdict(economic_inputs),
                    "notes": _optional_text(row.get("notes")),
                }
            )
    return rows


def merge_economic_catalog(
    candidates: Sequence[Mapping[str, Any]],
    catalog: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Une costos por ``(element, action)`` y aplica el gate a cada candidato."""
    by_key: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in catalog:
        key = (str(row.get("element") or ""), str(row.get("action") or ""))
        if key in by_key:
            raise ValueError(f"Clave económica duplicada: {key[0]}|{key[1]}")
        by_key[key] = row

    output: list[dict[str, Any]] = []
    for candidate in candidates:
        enriched = dict(candidate)
        key = (
            str(candidate.get("element") or ""),
            str(candidate.get("action") or ""),
        )
        match = by_key.get(key)
        if match is not None:
            nested = match.get("economic_inputs")
            if isinstance(nested, Mapping):
                enriched["economic_inputs"] = dict(nested)
            if match.get("project_id") is not None:
                enriched["economic_project_id"] = match.get("project_id")
        output.append(attach_economic_readiness(enriched))
    return output


__all__ = [
    "EconomicStatus",
    "EconomicInputs",
    "ECONOMIC_INPUT_FIELDS",
    "CATALOG_COLUMNS",
    "economic_inputs_from_mapping",
    "evaluate_economics",
    "assess_investment_readiness",
    "attach_economic_readiness",
    "summarize_investment_readiness",
    "load_economic_catalog",
    "merge_economic_catalog",
]
