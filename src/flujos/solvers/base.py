"""Contratos neutrales para desacoplar el modelo electrico de cada solver."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class Bus:
    id: str
    nominal_kv: float


@dataclass(frozen=True)
class Line:
    id: str
    from_bus: str
    to_bus: str
    length_km: float
    r_ohm_per_km: float
    x_ohm_per_km: float
    c_nf_per_km: float = 0.0
    max_current_ka: float = 1.0
    in_service: bool = True


@dataclass(frozen=True)
class Transformer:
    id: str
    hv_bus: str
    lv_bus: str
    sn_mva: float
    vk_percent: float
    vkr_percent: float
    in_service: bool = True


@dataclass(frozen=True)
class Load:
    id: str
    bus: str
    p_mw: float
    q_mvar: float
    in_service: bool = True


@dataclass(frozen=True)
class Generator:
    id: str
    bus: str
    p_mw: float
    vm_pu: float = 1.0
    in_service: bool = True


@dataclass(frozen=True)
class ExternalGrid:
    bus: str
    vm_pu: float = 1.0
    angle_deg: float = 0.0


@dataclass(frozen=True)
class NetworkModel:
    name: str
    buses: tuple[Bus, ...]
    lines: tuple[Line, ...] = ()
    transformers: tuple[Transformer, ...] = ()
    loads: tuple[Load, ...] = ()
    generators: tuple[Generator, ...] = ()
    external_grids: tuple[ExternalGrid, ...] = ()
    frequency_hz: float = 60.0
    metadata: dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.name.strip():
            raise ValueError("network name is required")
        if self.frequency_hz <= 0:
            raise ValueError("frequency_hz must be positive")
        bus_ids = [bus.id for bus in self.buses]
        if not bus_ids or len(bus_ids) != len(set(bus_ids)):
            raise ValueError("buses must be present and have unique ids")
        if any(bus.nominal_kv <= 0 for bus in self.buses):
            raise ValueError("bus nominal voltage must be positive")
        for label, identifiers in (
            ("lines", [item.id for item in self.lines]),
            ("transformers", [item.id for item in self.transformers]),
            ("loads", [item.id for item in self.loads]),
            ("generators", [item.id for item in self.generators]),
        ):
            if len(identifiers) != len(set(identifiers)) or any(
                not item.strip() for item in identifiers
            ):
                raise ValueError(f"{label} must have unique non-empty ids")
        known = set(bus_ids)
        references = [grid.bus for grid in self.external_grids]
        references += [item.bus for item in self.loads]
        references += [item.bus for item in self.generators]
        references += [item.from_bus for item in self.lines]
        references += [item.to_bus for item in self.lines]
        references += [item.hv_bus for item in self.transformers]
        references += [item.lv_bus for item in self.transformers]
        missing = sorted(set(references) - known)
        if missing:
            raise ValueError(f"unknown bus references: {', '.join(missing)}")
        if not self.external_grids:
            raise ValueError("at least one external grid/slack is required")
        if any(
            line.length_km <= 0
            or line.max_current_ka <= 0
            or line.r_ohm_per_km < 0
            or line.x_ohm_per_km < 0
            or line.r_ohm_per_km + line.x_ohm_per_km == 0
            for line in self.lines
        ):
            raise ValueError("invalid line length, ampacity or impedance")
        if any(
            item.sn_mva <= 0
            or item.vk_percent <= 0
            or item.vkr_percent < 0
            or item.vkr_percent > item.vk_percent
            for item in self.transformers
        ):
            raise ValueError("invalid transformer rating or impedance")
        numeric = [item.p_mw for item in self.loads]
        numeric += [item.q_mvar for item in self.loads]
        numeric += [item.p_mw for item in self.generators]
        if any(not isfinite(value) for value in numeric):
            raise ValueError("load and generator values must be finite")


@dataclass(frozen=True)
class BusResult:
    bus_id: str
    voltage_pu: float
    angle_deg: float


@dataclass(frozen=True)
class LineResult:
    line_id: str
    loading_percent: float


@dataclass(frozen=True)
class PowerFlowResult:
    solver: str
    converged: bool
    buses: tuple[BusResult, ...]
    lines: tuple[LineResult, ...]
    metadata: dict[str, str] = field(default_factory=dict)


@runtime_checkable
class PowerFlowSolver(Protocol):
    name: str

    def solve_power_flow(self, model: NetworkModel) -> PowerFlowResult: ...
