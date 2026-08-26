from __future__ import annotations

from pathlib import Path

import pytest

from flujos.ingestion import (
    ConsolidationError,
    build_network_model,
    consolidate_inputs,
    network_to_pinn_inputs,
)
from flujos.ingestion.consolidator import _read_dgs_ascii
from flujos.open_pipeline import run_open_pipeline


def _contract(tmp_path: Path, *, disconnected: bool = False) -> Path:
    buses = tmp_path / "buses.csv"
    lines = tmp_path / "lines.csv"
    loads = tmp_path / "loads.csv"
    buses.write_text(
        "system_id,revision,id,nominal_kv,is_slack\n"
        "OPEN-NET,R1,B1,20,true\n"
        "OPEN-NET,R1,B2,20,false\n" + ("OPEN-NET,R1,B3,20,false\n" if disconnected else ""),
        encoding="utf-8",
    )
    lines.write_text(
        "system_id,revision,id,from_bus,to_bus,length_km,r_ohm_per_km,x_ohm_per_km,max_current_ka\n"
        "OPEN-NET,R1,L1,B1,B2,1,0.2,0.4,0.4\n",
        encoding="utf-8",
    )
    loads.write_text(
        "system_id,revision,id,bus,p_mw,q_mvar\nOPEN-NET,R1,LD1,B2,1,0.2\n",
        encoding="utf-8",
    )
    output = tmp_path / "unified.json"
    consolidate_inputs([buses, lines, loads], output)
    return output


def test_dgs_ascii_is_split_into_powerfactory_classes(tmp_path: Path) -> None:
    dgs = tmp_path / "network.dgs"
    dgs.write_text(
        "* DIgSILENT DGS\n"
        "$$ElmTerm;FID(a:40);OP(a:1);loc_name(a:80);uknom(r)\n"
        "  1;C;B1;0,4\n\n"
        "$$ElmLne;FID(a:40);OP(a:1);loc_name(a:80);dline(r)\n"
        "  2;C;L1;0,125\n",
        encoding="utf-8",
    )
    tables = _read_dgs_ascii(dgs)
    assert tables["ElmTerm"][0]["FID"] == "1"
    assert tables["ElmTerm"][0]["uknom"] == "0,4"
    assert tables["ElmLne"][0]["loc_name"] == "L1"


def test_builds_neutral_network_from_unified_contract(tmp_path: Path) -> None:
    model = build_network_model(_contract(tmp_path))
    assert model.name == "OPEN-NET"
    assert len(model.buses) == 2
    assert model.external_grids[0].bus == "B1"
    assert model.loads[0].p_mw == 1.0


def test_rejects_electrical_island(tmp_path: Path) -> None:
    with pytest.raises(ConsolidationError, match="Barras aisladas"):
        build_network_model(_contract(tmp_path, disconnected=True))


def test_builds_physics_informed_tensors(tmp_path: Path) -> None:
    tensors = network_to_pinn_inputs(build_network_model(_contract(tmp_path)), base_mva=10)
    assert tensors["bus_order"] == ["B1", "B2"]
    assert tensors["slack_buses"] == ["B1"]
    assert tensors["p_inj"] == [0.0, -0.1]
    assert tensors["q_inj"] == [0.0, -0.02]
    assert tensors["g"][0][1] < 0


def test_rejects_missing_line_impedance(tmp_path: Path) -> None:
    contract = _contract(tmp_path)
    text = contract.read_text(encoding="utf-8")
    # El hash detecta incluso una modificación manual antes de llegar al adaptador.
    contract.write_text(
        text.replace('"x_ohm_per_km": 0.4', '"x_ohm_per_km": null'), encoding="utf-8"
    )
    with pytest.raises(ConsolidationError, match="alterado"):
        build_network_model(contract)


def test_runs_complete_open_pipeline(tmp_path: Path) -> None:
    output = tmp_path / "result.json"
    result = run_open_pipeline(_contract(tmp_path), output)
    assert output.is_file()
    assert result["solvers"]["pandapower"]["converged"] is True
    assert result["solvers"]["gridlabd"]["converged"] is True
    assert result["cross_validation"]["ok"] is True
    assert result["production_ready"] is True
    assert result["pinn_inputs"]["bus_order"] == ["B1", "B2"]
    assert result["network"]["parameter_quality"] == "provided"


def test_runs_open_pipeline_with_transformer(tmp_path: Path) -> None:
    buses = tmp_path / "buses.csv"
    transformers = tmp_path / "transformers.csv"
    loads = tmp_path / "loads.csv"
    buses.write_text(
        "system_id,revision,id,nominal_kv,is_slack\nTX-NET,R1,HV,20,true\nTX-NET,R1,LV,0.4,false\n",
        encoding="utf-8",
    )
    transformers.write_text(
        "system_id,revision,id,hv_bus,lv_bus,sn_mva,vk_percent,vkr_percent\n"
        "TX-NET,R1,T1,HV,LV,1,6,1\n",
        encoding="utf-8",
    )
    loads.write_text(
        "system_id,revision,id,bus,p_mw,q_mvar\nTX-NET,R1,LD1,LV,0.1,0.02\n",
        encoding="utf-8",
    )
    unified = tmp_path / "unified.json"
    consolidate_inputs([buses, transformers, loads], unified)
    result = run_open_pipeline(unified, tmp_path / "result.json")
    assert result["network"]["counts"]["transformers"] == 1
    assert result["production_ready"] is True
