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
