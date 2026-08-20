"""Backends intercambiables para calculo y validacion fisica."""

from flujos.solvers.base import (
    Bus,
    BusResult,
    ExternalGrid,
    Generator,
    Line,
    LineResult,
    Load,
    NetworkModel,
    PowerFlowResult,
    PowerFlowSolver,
    Transformer,
)
from flujos.solvers.gridlabd_backend import (
    GridlabdExecutionError,
    GridlabdSolver,
    GridlabdUnavailableError,
)
from flujos.solvers.pandapower_backend import PandapowerSolver, PandapowerUnavailableError
from flujos.solvers.powerfactory_adapter import powerfactory_result_to_neutral
from flujos.solvers.validation import ValidationTolerance, compare_power_flows

__all__ = [
    "Bus",
    "BusResult",
    "ExternalGrid",
    "Generator",
    "Line",
    "LineResult",
    "Load",
    "GridlabdExecutionError",
    "GridlabdSolver",
    "GridlabdUnavailableError",
    "NetworkModel",
    "PandapowerSolver",
    "PandapowerUnavailableError",
    "PowerFlowResult",
    "PowerFlowSolver",
    "ValidationTolerance",
    "compare_power_flows",
    "Transformer",
    "powerfactory_result_to_neutral",
]
