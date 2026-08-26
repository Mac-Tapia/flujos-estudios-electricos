from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from flujos.decision_layer.gnn.pinn import (
    PhysicsInformedLossConfig,
    physics_informed_loss,
    surrogate_may_approve_investment,
)
from flujos.solvers import (
    Bus,
    BusResult,
    ExternalGrid,
    GridlabdSolver,
    Line,
    LineResult,
    Load,
    NetworkModel,
    PandapowerSolver,
    PowerFlowResult,
    Transformer,
    ValidationTolerance,
    compare_power_flows,
    powerfactory_result_to_neutral,
)


def _network() -> NetworkModel:
    return NetworkModel(
        name="two_bus",
        buses=(Bus("source", 20.0), Bus("load", 20.0)),
        lines=(Line("L1", "source", "load", 1.0, 0.2, 0.4, max_current_ka=0.4),),
        loads=(Load("load-1", "load", 1.0, 0.2),),
        external_grids=(ExternalGrid("source", vm_pu=1.0),),
    )


def test_neutral_model_rejects_unknown_bus_reference():
    model = replace(_network(), loads=(Load("bad", "missing", 1.0, 0.0),))
    with pytest.raises(ValueError, match="unknown bus references"):
        model.validate()


def test_pandapower_backend_solves_real_ac_power_flow():
    result = PandapowerSolver().solve_power_flow(_network())
    assert result.converged is True
    assert result.solver == "pandapower"
    assert len(result.buses) == 2
    assert 0.9 < result.buses[1].voltage_pu < 1.0
    assert result.lines[0].loading_percent > 0.0


def test_gridlabd_backend_solves_real_three_phase_power_flow():
    result = GridlabdSolver(timeout_seconds=30).solve_power_flow(_network())
    assert result.converged is True
    assert result.solver == "gridlab-d"
    assert len(result.buses) == 2
    assert 0.9 < result.buses[1].voltage_pu < 1.0
    assert result.metadata["model_scope"].startswith("balanced ABCN")


def test_gridlabd_accepts_zero_loss_and_parallel_transformers():
    model = NetworkModel(
        name="parallel_transformers",
        buses=(Bus("hv", 10.0), Bus("lv", 0.4)),
        transformers=(
            Transformer("T1", "hv", "lv", 0.63, 4.0, 0.0),
            Transformer("T2", "hv", "lv", 0.63, 4.0, 0.0),
        ),
        loads=(Load("load", "lv", 0.01, 0.002),),
        external_grids=(ExternalGrid("hv"),),
    )
    result = GridlabdSolver(timeout_seconds=30).solve_power_flow(model)
    assert result.converged is True
    assert result.metadata["parallel_transformers_reduced"] == "1"
    assert result.metadata["transformer_resistance_floor_pu"] == "1e-09"


def test_pandapower_and_gridlabd_agree_on_two_bus_voltage():
    model = _network()
    pandapower = PandapowerSolver().solve_power_flow(model)
    gridlabd = GridlabdSolver(timeout_seconds=30).solve_power_flow(model)
    report = compare_power_flows(
        pandapower,
        gridlabd,
        ValidationTolerance(voltage_pu=0.005, angle_deg=0.5, require_line_coverage=False),
    )
    assert report["ok"] is True
    assert report["approval_allowed"] is False


def test_cross_validation_fails_outside_tolerance_and_never_approves():
    reference = PowerFlowResult(
        "powerfactory", True,
        (BusResult("B1", 1.0, 0.0),),
        (LineResult("L1", 50.0),),
    )
    candidate = PowerFlowResult(
        "pandapower", True,
        (BusResult("B1", 0.98, 1.0),),
        (LineResult("L1", 55.0),),
    )
    report = compare_power_flows(reference, candidate, ValidationTolerance())
    assert report["ok"] is False
    assert {item["metric"] for item in report["issues"]} == {
        "voltage_pu", "angle_deg", "loading_percent"
    }
    assert report["approval_allowed"] is False


def test_physics_informed_objective_penalizes_inconsistent_state():
    g = np.array([[1.0, -1.0], [-1.0, 1.0]])
    b = np.zeros((2, 2))
    v = np.ones(2)
    theta = np.zeros(2)
    consistent = physics_informed_loss(v, theta, np.zeros(2), np.zeros(2), g, b)
    inconsistent = physics_informed_loss(v, theta, np.ones(2), np.zeros(2), g, b)
    assert consistent["total"] == 0.0
    assert inconsistent["physics"] > 0.0
    assert surrogate_may_approve_investment() is False


def test_physics_loss_configuration_rejects_disabled_physics():
    with pytest.raises(ValueError, match="physics_weight"):
        PhysicsInformedLossConfig(physics_weight=0.0)


def test_powerfactory_adapter_uses_explicit_export_contract():
    result = powerfactory_result_to_neutral(
        {
            "status": "success",
            "ok": True,
            "scenario": "base",
            "summary": {"converged": True},
            "records": [
                {"element": "B1", "class": "ElmTerm", "u_pu": 1.0, "phi_deg": 0.0},
                {"element": "L1", "class": "ElmLne", "loading_pct": 42.0},
            ],
        }
    )
    assert result.solver == "powerfactory.ComLdf"
    assert result.buses[0].bus_id == "B1"
    assert result.lines[0].loading_percent == 42.0


def test_powerfactory_adapter_rejects_nonconverged_result():
    with pytest.raises(ValueError, match="not converged"):
        powerfactory_result_to_neutral(
            {"status": "failed", "ok": False, "summary": {"converged": False}}
        )
