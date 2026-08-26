"""Contratos comunes para ubicación de equipos y planificación multianual."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class Scenario:
    identifier: str
    year: int
    probability: float
    source: str
    checksum: str
    assumptions: Mapping[str, Any]
    coverage: float
    quality: str
    demand_level: str = "maximum"
    operating_state: str = "normal"
    growth_sensitivity: str = "medium"
    distributed_generation: str = "minimum"
    season: str = "representative"
    failed_component: str | None = None

    def errors(self) -> list[str]:
        errors = []
        if not self.identifier or not self.source or not self.checksum:
            errors.append("scenario.traceability")
        if self.year < 0 or not 0 <= self.probability <= 1:
            errors.append("scenario.year_or_probability")
        if not 0 <= self.coverage <= 1 or self.quality not in {"high", "medium", "low"}:
            errors.append("scenario.coverage_or_quality")
        return errors


@dataclass(frozen=True)
class PlanningInput:
    topology: Mapping[str, Any]
    buses: tuple[Mapping[str, Any], ...]
    lines: tuple[Mapping[str, Any], ...]
    transformers: tuple[Mapping[str, Any], ...]
    feeders: tuple[Mapping[str, Any], ...]
    protection_devices: tuple[Mapping[str, Any], ...]
    voltage_control_devices: tuple[Mapping[str, Any], ...]
    customers: tuple[Mapping[str, Any], ...]
    hourly_profiles: tuple[Mapping[str, Any], ...]
    failure_data: tuple[Mapping[str, Any], ...]
    coordinates: tuple[Mapping[str, Any], ...]
    economics: Mapping[str, Any]
    annual_growth: Mapping[int, float]
    source_checksums: Mapping[str, str]

    def validate(self) -> dict[str, Any]:
        missing = []
        for name in (
            "topology",
            "buses",
            "lines",
            "feeders",
            "protection_devices",
            "customers",
            "hourly_profiles",
            "failure_data",
            "coordinates",
            "economics",
            "source_checksums",
        ):
            if not getattr(self, name):
                missing.append(name)
        for key in ("currency", "base_year", "discount_rate", "equipment_life_years"):
            if self.economics.get(key) is None:
                missing.append(f"economics.{key}")
        return {
            "complete": not missing,
            "status": "complete" if not missing else "incomplete",
            "missing": sorted(missing),
        }


@dataclass(frozen=True)
class PlanningResult:
    screening_complete: bool = False
    optimization_complete: bool = False
    technical_validation_complete: bool = False
    economic_evaluation_complete: bool = False
    pide_evidence_complete: bool = False
    requires_human_review: bool = True
    status: str = "incomplete"
    details: Mapping[str, Any] = field(default_factory=dict)
