"""Tests de normativas, geo y propuestas reguladas."""

from __future__ import annotations

from flujos.geo import export_plan_geography
from flujos.norms import check_loading, check_voltage, load_norms


def test_load_peru_coes_pr08_profile():
    p = load_norms()
    assert p.key == "peru_coes_pr08"
    assert abs(p.v_normal.min - 0.93) < 1e-9
    assert abs(p.v_normal.max - 1.07) < 1e-9
    assert p.loading_normal_max == 100.0
    assert p.loading_line_n1_max == 120.0
    assert any("PR-08" in r for r in p.references)


def test_voltage_and_loading_checks():
    p = load_norms(profile="peru_coes_pr08")
    assert check_voltage(1.00, p)["ok"]
    assert not check_voltage(0.90, p)["ok"]  # fuera de ±7% normal
    assert check_voltage(0.90, p, contingency=True)["ok"]  # N-1 permite -10%
    assert check_loading(100.0, p)["ok"]
    assert not check_loading(110.0, p)["ok"]
    assert not check_loading(130.0, p, contingency=True, element_class="ElmLne")["ok"]
    assert check_loading(130.0, p, state="exceptional", element_class="ElmLne")["ok"]


def test_ieee_profile_stricter_voltage():
    p = load_norms(profile="ieee_iec_planning")
    assert check_voltage(0.96, p)["ok"]
    assert not check_voltage(0.94, p)["ok"]


def test_export_plan_geography_kml_and_map(tmp_path):
    plan = {
        "actions": [
            {"element": "L1", "action": "uprate", "severity": 1.2, "investment_proxy": 2.0},
            {"element": "TR1", "action": "replace_transformer", "severity": 2.0, "investment_proxy": 3.0},
        ]
    }
    out = export_plan_geography(plan, stem="test_geo")
    assert out["n_features"] == 2
    assert out["kml"].endswith(".kml")
    assert out["map_html"].endswith(".html")
    assert "earth.google.com" in out["google_earth_url"]
