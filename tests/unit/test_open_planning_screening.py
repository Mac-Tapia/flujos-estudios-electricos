from flujos.planning.open_screening import build_open_planning_screening


def test_builds_geographic_candidates_for_three_open_planning_studies() -> None:
    preview = {
        "features": [
            {"type": "Feature", "id": "B1", "geometry": {"type": "Point", "coordinates": [-73, -3]}, "properties": {"id": "B1", "element_type": "bus"}},
            {"type": "Feature", "id": "L1", "geometry": {"type": "LineString", "coordinates": [[-73, -3], [-73.1, -3.1]]}, "properties": {"id": "L1", "element_type": "line", "from_bus": "B1", "to_bus": "B2", "electrical_depth": 5}},
            {"type": "Feature", "id": "TIE1", "geometry": {"type": "LineString", "coordinates": [[-73, -3], [-73.2, -3.2]]}, "properties": {"id": "TIE1", "element_type": "line", "network_role": "tie", "from_feeder_id": "F1", "to_feeder_id": "F2"}},
        ]
    }
    result = {"solvers": {"pandapower": {"buses": [{"bus_id": "B1", "voltage_pu": 0.93}]}}}
    output = build_open_planning_screening(preview, result, {"recloser_siting", "voltage_regulator_siting", "load_transfer"})
    assert output["studies"]["voltage_regulator_siting"]["candidates"][0]["priority"] == "high"
    assert output["studies"]["recloser_siting"]["candidates"][0]["element"] == "L1"
    assert output["studies"]["load_transfer"]["candidates"][0]["tie"] == "TIE1"
