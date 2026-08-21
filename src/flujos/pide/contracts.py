"""Contratos estrictos para el estudio de largo plazo y el PIDE."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Mapping


class EvidenceStatus(str, Enum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    INVALID = "invalid"
    NOT_APPLICABLE = "not_applicable"


PIDE_RUBRICS = (
    "ampliacion_y_reforzamiento",
    "mejoramiento",
    "remodelacion",
    "innovacion_tecnologica_y_eficiencia_energetica",
    "seguridad_electrica_y_seguridad_de_suministro",
)
LONG_TERM_YEARS = (4, 8, 12, 16, 20)
PIDE_HORIZON_YEARS = (4, 5, 6, 7)


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True)
class MarketRecord:
    year: int
    system_code: str
    voltage_level: str
    consumption_sector: str
    market_type: str
    energy_mwh: float
    maximum_demand_mw: float
    load_factor: float | None = None
    losses_mwh: float | None = None
    source: str = ""

    def errors(self) -> list[str]:
        errors: list[str] = []
        if self.year <= 0:
            errors.append("market.year")
        for name in ("system_code", "voltage_level", "consumption_sector", "market_type", "source"):
            if not str(getattr(self, name)).strip():
                errors.append(f"market.{name}")
        for name in ("energy_mwh", "maximum_demand_mw"):
            value = getattr(self, name)
            if not _finite(value) or value < 0:
                errors.append(f"market.{name}")
        if self.load_factor is not None and (
            not _finite(self.load_factor) or not 0 <= self.load_factor <= 1
        ):
            errors.append("market.load_factor")
        return errors


@dataclass(frozen=True)
class LoadPoint:
    code: str
    system_code: str
    easting_m: float
    northing_m: float
    utm_zone: int
    hemisphere: str
    demand_mw: float
    concentrated: bool = False
    is_public_lighting: bool = False
    source: str = ""

    def errors(self) -> list[str]:
        errors: list[str] = []
        if not self.code or not self.system_code or not self.source:
            errors.append("load_point.identity_or_source")
        if not 1 <= self.utm_zone <= 60 or self.hemisphere.upper() not in {"N", "S"}:
            errors.append("load_point.crs")
        if not _finite(self.easting_m) or not 100_000 <= self.easting_m <= 900_000:
            errors.append("load_point.easting_m")
        if not _finite(self.northing_m) or not 0 <= self.northing_m <= 10_000_000:
            errors.append("load_point.northing_m")
        if not _finite(self.demand_mw) or self.demand_mw < 0:
            errors.append("load_point.demand_mw")
        return errors


@dataclass(frozen=True)
class PIDEProject:
    code: str
    name: str
    system_code: str
    rubric: str
    horizon_year: int
    location: Mapping[str, Any]
    objective: str
    scope: str
    technical_specifications: Mapping[str, Any]
    users: int
    demand_kw: float
    energy_kwh: float
    mt_network_km: float = 0.0
    sed_kva: float = 0.0
    bt_sp_network_km: float = 0.0
    bt_ap_network_km: float = 0.0
    technical_evaluation: Mapping[str, Any] = field(default_factory=dict)
    economic_inputs: Mapping[str, Any] = field(default_factory=dict)
    schedule: tuple[Mapping[str, Any], ...] = ()
    general: bool = False
    current_demand_vad_recognized: bool | None = None

    def errors(self) -> list[str]:
        errors: list[str] = []
        for name in ("code", "name", "system_code", "objective", "scope"):
            if not str(getattr(self, name)).strip():
                errors.append(f"project.{name}")
        if self.rubric not in PIDE_RUBRICS:
            errors.append("project.rubric")
        if self.horizon_year not in PIDE_HORIZON_YEARS:
            errors.append("project.horizon_year")
        for name in (
            "users",
            "demand_kw",
            "energy_kwh",
            "mt_network_km",
            "sed_kva",
            "bt_sp_network_km",
            "bt_ap_network_km",
        ):
            value = getattr(self, name)
            if not _finite(value) or value < 0:
                errors.append(f"project.{name}")
        for name in ("department", "province", "district"):
            if not str(self.location.get(name, "")).strip():
                errors.append(f"project.location.{name}")
        if self.current_demand_vad_recognized is None:
            errors.append("project.current_demand_vad_recognized")
        return errors


@dataclass(frozen=True)
class LongTermAlternative:
    code: str
    name: str
    system_code: str
    rubric: str
    horizon_year: int
    users: int
    demand_kw: float
    energy_kwh: float
    mt_network_km: float = 0.0
    sed_kva: float = 0.0
    bt_network_km: float = 0.0
    preliminary_technical_evaluation: Mapping[str, Any] = field(default_factory=dict)
    preliminary_economic_evaluation: Mapping[str, Any] = field(default_factory=dict)
    user_benefits: Mapping[str, Any] = field(default_factory=dict)

    def errors(self) -> list[str]:
        errors: list[str] = []
        if not self.code or not self.name or not self.system_code:
            errors.append("long_term_alternative.identity")
        if self.rubric not in PIDE_RUBRICS:
            errors.append("long_term_alternative.rubric")
        if self.horizon_year not in LONG_TERM_YEARS:
            errors.append("long_term_alternative.horizon_year")
        if not self.preliminary_technical_evaluation:
            errors.append("long_term_alternative.preliminary_technical_evaluation")
        if not self.preliminary_economic_evaluation:
            errors.append("long_term_alternative.preliminary_economic_evaluation")
        if not self.user_benefits:
            errors.append("long_term_alternative.user_benefits")
        return errors


@dataclass(frozen=True)
class PIDEStudyInput:
    company: str
    base_year: int
    systems: tuple[Mapping[str, Any], ...]
    market_history: tuple[MarketRecord, ...]
    load_points: tuple[LoadPoint, ...]
    asset_inventory: tuple[Mapping[str, Any], ...]
    study_results: Mapping[str, Any]
    long_term_alternatives: tuple[LongTermAlternative, ...]
    projects: tuple[PIDEProject, ...]
    available_budget_by_year: Mapping[int, float]
    discount_rate: float | None
    currency: str | None
    cost_base_year: int | None
    cost_sources: tuple[str, ...] = ()
    responsible: str = ""

    def validate(self) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []
        if not self.company.strip():
            errors.append("company")
        if self.base_year <= 0:
            errors.append("base_year")
        if not self.systems:
            errors.append("systems")
        history_years = {r.year for r in self.market_history}
        required = set(range(self.base_year - 9, self.base_year + 1))
        missing_history = sorted(required - history_years)
        if missing_history:
            errors.append("market_history_10_years")
        for record in self.market_history:
            errors.extend(record.errors())
        for point in self.load_points:
            errors.extend(point.errors())
        if not self.asset_inventory:
            errors.append("asset_inventory")
        for project in self.projects:
            errors.extend(project.errors())
        for alternative in self.long_term_alternatives:
            errors.extend(alternative.errors())
        alternative_years = {
            alternative.horizon_year for alternative in self.long_term_alternatives
        }
        for year in LONG_TERM_YEARS:
            if year not in alternative_years:
                errors.append(f"long_term_alternatives.year_{year}")
        if (
            self.discount_rate is None
            or not _finite(self.discount_rate)
            or self.discount_rate <= -1
        ):
            errors.append("discount_rate")
        if not self.currency:
            errors.append("currency")
        if self.cost_base_year is None:
            errors.append("cost_base_year")
        if not self.cost_sources:
            errors.append("cost_sources")
        if not self.responsible:
            warnings.append("responsible")
        for year in PIDE_HORIZON_YEARS:
            if year not in self.available_budget_by_year:
                errors.append(f"available_budget_by_year.{year}")
        unique_errors = sorted(set(errors))
        return {
            "status": EvidenceStatus.COMPLETE.value
            if not unique_errors
            else EvidenceStatus.INCOMPLETE.value,
            "complete": not unique_errors,
            "errors": unique_errors,
            "warnings": sorted(set(warnings)),
            "missing_history_years": missing_history,
        }


def evidence_gate(requirements: Mapping[str, Any]) -> dict[str, Any]:
    """Evalúa evidencia sin convertir valores ausentes en cero o cumplimiento."""
    missing = sorted(
        key
        for key, value in requirements.items()
        if value is None or value is False or value == "" or value == []
    )
    return {
        "status": EvidenceStatus.COMPLETE.value if not missing else EvidenceStatus.INCOMPLETE.value,
        "complete": not missing,
        "missing": missing,
        "requirements": dict(requirements),
    }


def records_errors(records: Iterable[Any]) -> list[str]:
    errors: list[str] = []
    for record in records:
        validator = getattr(record, "errors", None)
        if callable(validator):
            errors.extend(validator())
    return sorted(set(errors))
