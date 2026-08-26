from flujos.ingestion.dgs_network_builder import build_dgs_geojson


def test_dgs_geojson_uses_real_coordinates_and_excludes_zero_origin() -> None:
    tables = {
        "ElmTerm": [
            {"FID": "B1", "loc_name": "Inicio", "GPSlat": "-3,75", "GPSlon": "-73,25", "uknom": "10"},
            {"FID": "B2", "loc_name": "Fin", "GPSlat": "-3,76", "GPSlon": "-73,24", "uknom": "10"},
            {"FID": "B0", "loc_name": "Sin coordenada", "GPSlat": "0", "GPSlon": "0", "uknom": "10"},
        ],
        "StaCubic": [
            {"obj_id": "L1", "fold_id": "B1"},
            {"obj_id": "L1", "fold_id": "B2"},
        ],
        "ElmLne": [{"FID": "L1", "loc_name": "Alimentador"}],
    }
    geojson = build_dgs_geojson(
        tables,
        bus_results={"B1": {"voltage_pu": 0.97, "angle_deg": -1.0}},
        line_results={"L1": {"loading_percent": 81.5}},
    )
    features = geojson["features"]
    assert len(features) == 3
    assert {item["properties"]["id"] for item in features} == {"B1", "B2", "L1"}
    line = next(item for item in features if item["properties"]["id"] == "L1")
    assert line["geometry"]["coordinates"] == [[-73.25, -3.75], [-73.24, -3.76]]
    assert line["properties"]["loading_percent"] == 81.5


def test_dgs_geojson_preserves_exported_route_and_normative_status() -> None:
    tables = {
        "ElmTerm": [
            {"FID": "B1", "GPSlat": "51", "GPSlon": "9", "uknom": "10"},
            {"FID": "B2", "GPSlat": "51,01", "GPSlon": "9,02", "uknom": "10"},
        ],
        "StaCubic": [
            {"obj_id": "L1", "fold_id": "B1"},
            {"obj_id": "L1", "fold_id": "B2"},
        ],
        "ElmLne": [{"FID": "L1", "GPScoords:MATRIX": "M1"}],
        "Matrix": [
            {"FID": "M1", "MatRow": "0", "MatColumn": "0", "Val": "51,001"},
            {"FID": "M1", "MatRow": "0", "MatColumn": "1", "Val": "9,002"},
            {"FID": "M1", "MatRow": "1", "MatColumn": "0", "Val": "51,008"},
            {"FID": "M1", "MatRow": "1", "MatColumn": "1", "Val": "9,018"},
        ],
    }
    geojson = build_dgs_geojson(
        tables,
        line_results={"L1": {"loading_percent": 105.0}},
        normative={
            "profile": "peru_coes_pr08",
            "voltage_min_pu": 0.93,
            "voltage_max_pu": 1.07,
            "loading_max_percent": 100.0,
        },
    )
    line = next(item for item in geojson["features"] if item["properties"]["id"] == "L1")
    assert len(line["geometry"]["coordinates"]) == 4
    assert line["properties"]["geometry_source"] == "DGS_GPScoords_MATRIX"
    assert line["properties"]["routing_status"] == "dgs_georeferenced_route"
    assert line["properties"]["compliance_status"] == "violation"


def test_dgs_geojson_preserves_transformer_and_converter_classes() -> None:
    tables = {
        "ElmTerm": [
            {"FID": "HV", "GPSlat": "-3.75", "GPSlon": "-73.25", "uknom": "60"},
            {"FID": "MV", "GPSlat": "-3.76", "GPSlon": "-73.24", "uknom": "22.9"},
            {"FID": "DC", "GPSlat": "-3.77", "GPSlon": "-73.23", "uknom": "1.5"},
        ],
        "StaCubic": [
            {"obj_id": "TR1", "fold_id": "HV"},
            {"obj_id": "TR1", "fold_id": "MV"},
            {"obj_id": "VSC1", "fold_id": "MV"},
            {"obj_id": "VSC1", "fold_id": "DC"},
        ],
        "ElmTr2": [{"FID": "TR1", "loc_name": "Transformador"}],
        "ElmVsc": [{"FID": "VSC1", "loc_name": "Conversor"}],
    }

    geojson = build_dgs_geojson(tables)

    equipment = {item["properties"]["id"]: item for item in geojson["features"]}
    assert equipment["TR1"]["properties"]["element_type"] == "transformer"
    assert equipment["TR1"]["properties"]["source_class"] == "ElmTr2"
    assert equipment["VSC1"]["properties"]["element_type"] == "converter"
    assert equipment["VSC1"]["geometry"]["type"] == "LineString"
