from __future__ import annotations

from pathlib import Path

import pytest

from flujos.automatic_pipeline import discover_inputs, run_automatic_pipeline
from flujos.ingestion import ConsolidationError


def _write_network(directory: Path) -> None:
    directory.mkdir()
    (directory / "buses.csv").write_text(
        "system_id,revision,id,nominal_kv,is_slack\n"
        "AUTO-NET,R1,B1,20,true\nAUTO-NET,R1,B2,20,false\n",
        encoding="utf-8",
    )
    (directory / "lines.csv").write_text(
        "system_id,revision,id,from_bus,to_bus,length_km,r_ohm_per_km,x_ohm_per_km,max_current_ka\n"
        "AUTO-NET,R1,L1,B1,B2,1,0.2,0.4,0.4\n",
        encoding="utf-8",
    )
    (directory / "loads.csv").write_text(
        "system_id,revision,id,bus,p_mw,q_mvar\nAUTO-NET,R1,LD1,B2,1,0.2\n",
        encoding="utf-8",
    )


def test_discovers_only_supported_files(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    _write_network(incoming)
    (incoming / "notes.exe").write_bytes(b"ignored")
    assert [path.name for path in discover_inputs(incoming)] == [
        "buses.csv",
        "lines.csv",
        "loads.csv",
    ]


def test_rejects_empty_input_directory(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    with pytest.raises(ConsolidationError, match="No hay archivos"):
        discover_inputs(incoming)


def test_runs_every_stage_with_one_call(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    _write_network(incoming)
    summary = run_automatic_pipeline(
        input_directory=incoming,
        unified_output=tmp_path / "unified.json",
        result_output=tmp_path / "result.json",
    )
    assert summary["ok"] is True
    assert summary["system_id"] == "AUTO-NET"
    assert summary["sources"] == 3
    assert Path(summary["unified_output"]).is_file()
    assert Path(summary["result_output"]).is_file()
