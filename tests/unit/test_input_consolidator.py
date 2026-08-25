from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from flujos.ingestion import ConsolidationError, consolidate_inputs, load_unified_model


def test_consolidates_csv_excel_and_geojson(tmp_path: Path) -> None:
    csv_path = tmp_path / "buses.csv"
    csv_path.write_text("system_id,revision,bus,kv\nRED-01,R3,B1,22.9\n", encoding="utf-8")
    excel_path = tmp_path / "loads.xlsx"
    pd.DataFrame([{"system_id": "RED-01", "revision": "R3", "bus": "B1", "p_mw": 2.5}]).to_excel(excel_path, index=False)
    geo_path = tmp_path / "lines.geojson"
    geo_path.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"system_id": "RED-01", "revision": "R3", "id": "L1"}, "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}}]}), encoding="utf-8")

    output = tmp_path / "unified.json"
    model = consolidate_inputs([csv_path, excel_path, geo_path], output)

    assert model["ready_for_modules"] is True
    assert model["system_id"] == "RED-01"
    assert model["revision"] == "R3"
    assert model["validation"] == {"errors": [], "source_count": 3, "dataset_count": 3}
    assert output.is_file()
    assert len(model["content_sha256"]) == 64
    assert load_unified_model(output)["datasets"] == model["datasets"]


def test_loader_rejects_tampered_model(tmp_path: Path) -> None:
    source = tmp_path / "source.csv"
    output = tmp_path / "out.json"
    source.write_text("system_id,revision,id\nA,R1,1\n", encoding="utf-8")
    consolidate_inputs([source], output)
    payload = json.loads(output.read_text(encoding="utf-8"))
    payload["revision"] = "ALTERADA"
    output.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ConsolidationError, match="alterado"):
        load_unified_model(output)


def test_rejects_mixed_systems(tmp_path: Path) -> None:
    first = tmp_path / "a.csv"
    second = tmp_path / "b.csv"
    first.write_text("system_id,revision,id\nA,R1,1\n", encoding="utf-8")
    second.write_text("system_id,revision,id\nB,R1,2\n", encoding="utf-8")
    with pytest.raises(ConsolidationError, match="sistemas distintos"):
        consolidate_inputs([first, second], tmp_path / "out.json")


def test_requires_identity_or_explicit_override(tmp_path: Path) -> None:
    source = tmp_path / "plain.csv"
    source.write_text("bus,kv\nB1,10\n", encoding="utf-8")
    with pytest.raises(ConsolidationError, match="system_id"):
        consolidate_inputs([source], tmp_path / "out.json")
    model = consolidate_inputs([source], tmp_path / "out.json", system_id="S", revision="R")
    assert model["ready_for_modules"] is True


def test_expands_safe_zip(tmp_path: Path) -> None:
    package = tmp_path / "cyme.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("tables/nodes.csv", "system_id,revision,node\nCYME-1,2026-08,N1\n")
    model = consolidate_inputs([package], tmp_path / "out.json")
    assert model["system_id"] == "CYME-1"
    assert model["sources"][0]["name"] == "nodes.csv"


def test_rejects_zip_path_traversal(tmp_path: Path) -> None:
    package = tmp_path / "bad.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("../escape.csv", "system_id,revision,id\nA,R1,1\n")
    with pytest.raises(ConsolidationError, match="Ruta insegura"):
        consolidate_inputs([package], tmp_path / "out.json")


def test_derives_system_identity_from_company_place_and_utm(tmp_path: Path) -> None:
    source = tmp_path / "network.csv"
    source.write_text(
        "empresa,tipo_empresa,distrito,revision,easting,northing,epsg,bus\n"
        "Electro Selva,distribuidora,Iquitos,R4,694000,9585000,32718,B1\n"
        "Electro Selva,distribuidora,Iquitos,R4,695000,9586000,32718,B2\n",
        encoding="utf-8",
    )
    model = consolidate_inputs([source], tmp_path / "out.json")
    assert model["system_id"].startswith("AUTO-ELECTRO-SELVA-")
    assert model["identity"]["company_type"] == "distribuidora"
    assert model["identity"]["places"] == ["Iquitos"]
    assert model["identity"]["crs"] == {"epsg": 32718, "utm_zone": 18, "hemisphere": "S"}
    assert model["identity"]["spatial"]["point_count"] == 2


def test_rejects_utm_coordinates_without_crs(tmp_path: Path) -> None:
    source = tmp_path / "network.csv"
    source.write_text(
        "empresa,revision,easting,northing,bus\nUtility,R1,500000,9500000,B1\n",
        encoding="utf-8",
    )
    with pytest.raises(ConsolidationError, match="falta zona/hemisferio o EPSG"):
        consolidate_inputs([source], tmp_path / "out.json")


def test_rejects_different_companies_in_same_batch(tmp_path: Path) -> None:
    source = tmp_path / "network.csv"
    source.write_text(
        "empresa,revision,easting,northing,epsg,bus\n"
        "Empresa A,R1,500000,9500000,32718,B1\n"
        "Empresa B,R1,500100,9500100,32718,B2\n",
        encoding="utf-8",
    )
    with pytest.raises(ConsolidationError, match="empresas distintas"):
        consolidate_inputs([source], tmp_path / "out.json")


def test_parses_sectioned_cyme_txt_without_treating_metadata_as_loads(tmp_path: Path) -> None:
    source = tmp_path / "CARGA_030826.txt"
    source.write_text(
        "[GENERAL]\n"
        "DATE=03/08/2026 10:36:31\n"
        "CYMDIST_VERSION=4.7\n\n"
        "[LOADS]\n"
        "FORMAT_LOADS=SectionID,DeviceNumber,LoadType,Connection,Location\n"
        "SEC-1,DEV-1,SPOT,0,1\n\n"
        "[CUSTOMER LOADS]\n"
        "FORMAT_CUSTOMERLOADS=SectionID,DeviceNumber,Value1,Value2\n"
        "SEC-1,DEV-1,25.0,4.0\n",
        encoding="utf-8",
    )

    model = consolidate_inputs(
        [source], tmp_path / "out.json", system_id="CYME-1", revision="R1"
    )

    assert model["datasets"] == {
        "CARGA_030826::LOADS": [
            {
                "SectionID": "SEC-1",
                "DeviceNumber": "DEV-1",
                "LoadType": "SPOT",
                "Connection": "0",
                "Location": "1",
            }
        ],
        "CARGA_030826::CUSTOMERLOADS": [
            {"SectionID": "SEC-1", "DeviceNumber": "DEV-1", "Value1": "25.0", "Value2": "4.0"}
        ],
    }
    assert all("line" not in row for rows in model["datasets"].values() for row in rows)
