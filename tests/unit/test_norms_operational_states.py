"""Regresion exhaustiva de los estados operativos PR-08."""

from __future__ import annotations

import math

import pytest

from flujos.norms import (
    DynamicVoltageCriteria,
    FrequencyBand,
    NormProfile,
    OperatingState,
    OperationalState,
    VoltageBand,
    VoltageBandByKv,
    check_dynamic_voltage,
    check_frequency,
    check_loading,
    check_voltage,
    evaluate_records_against_norms,
    load_norms,
    normalize_operational_state,
    operating_criteria_for,
    voltage_band_for,
)


@pytest.fixture
def pr08():
    return load_norms(profile="peru_coes_pr08")


def test_pr08_declares_every_operational_state(pr08):
    assert set(pr08.states) == set(OperationalState)
    assert OperatingState is OperationalState
    assert {state.value for state in pr08.states} == {
        "normal",
        "contingency_n1",
        "dynamic_contingency",
        "alert",
        "exceptional",
        "planning_screen",
    }
    assert all(pr08.criteria(state).state is state for state in OperationalState)


def test_legacy_profile_attributes_follow_normal_and_n1(pr08):
    assert (pr08.freq_min, pr08.freq_max) == (59.64, 60.36)
    assert pr08.v_normal == VoltageBand(0.93, 1.07)
    assert pr08.v_n1_default == VoltageBand(0.90, 1.075)
    assert pr08.v_n1_ge_200 == VoltageBand(0.90, 1.075)
    assert pr08.v_n1_100_200 == VoltageBand(0.90, 1.10)
    assert pr08.loading_normal_max == 100.0
    assert pr08.loading_line_n1_max == 120.0
    assert pr08.loading_tr_n1_max == 120.0
    assert pr08.planning_screen_threshold == 80.0


@pytest.mark.parametrize("frequency", [59.64, 60.0, 60.36])
def test_normal_frequency_band_is_inclusive(pr08, frequency):
    result = check_frequency(frequency, pr08)
    assert result["ok"]
    assert result["min"] == 59.64
    assert result["max"] == 60.36
    assert result["operational_state"] == "normal"


@pytest.mark.parametrize("frequency", [59.639, 60.361])
def test_normal_frequency_rejects_values_outside_band(pr08, frequency):
    assert not check_frequency(frequency, pr08)["ok"]


@pytest.mark.parametrize("state", ["alert", OperationalState.DYNAMIC_CONTINGENCY])
def test_alert_and_dynamic_frequency_use_wider_band(pr08, state):
    assert check_frequency(59.2, pr08, state=state)["ok"]
    assert check_frequency(61.0, pr08, state=state)["ok"]
    assert not check_frequency(59.19, pr08, state=state)["ok"]
    assert not check_frequency(61.01, pr08, state=state)["ok"]


@pytest.mark.parametrize(
    ("kv", "expected_max"),
    [
        (100.0, 1.075),  # fallback: el intervalo regulado es > 100 kV
        (100.0001, 1.10),
        (138.0, 1.10),
        (200.0, 1.10),
        (200.0001, 1.075),
        (220.0, 1.075),
        (500.0, 1.075),
        (500.0001, 1.075),  # fallback fuera del rango explicitado
    ],
)
def test_n1_voltage_bands_respect_kv_boundaries(pr08, kv, expected_max):
    band = voltage_band_for(pr08, state="contingency_n1", kv=kv)
    assert band.min == 0.90
    assert band.max == expected_max


def test_check_voltage_reports_state_and_legacy_contingency(pr08):
    legacy = check_voltage(1.09, pr08, contingency=True, kv=138.0)
    explicit = check_voltage(1.09, pr08, state="contingency_n1", kv=138.0)
    assert legacy == explicit
    assert legacy["ok"]
    assert legacy["contingency"]
    assert legacy["operational_state"] == "contingency_n1"
    assert not check_voltage(1.09, pr08, state="contingency_n1", kv=220.0)["ok"]
    assert not check_voltage(math.nan, pr08)["ok"]


@pytest.mark.parametrize("element_class", ["ElmLne", "line", "ElmCoup"])
def test_n1_line_and_non_transformer_limit_is_120(pr08, element_class):
    assert check_loading(120.0, pr08, state="contingency_n1", element_class=element_class)[
        "ok"
    ]
    result = check_loading(
        120.001,
        pr08,
        state="contingency_n1",
        element_class=element_class,
    )
    assert not result["ok"]
    assert result["limit_pct"] == 120.0


@pytest.mark.parametrize("element_class", ["ElmTr2", "ElmTr3", "trafo", "transformer"])
def test_n1_transformer_limit_is_120(pr08, element_class):
    assert check_loading(120.0, pr08, contingency=True, element_class=element_class)["ok"]
    assert not check_loading(120.1, pr08, contingency=True, element_class=element_class)[
        "ok"
    ]


def test_exceptional_limits_are_not_used_for_ordinary_n1(pr08):
    assert not check_loading(130.0, pr08, state="contingency_n1", element_class="ElmLne")[
        "ok"
    ]
    exceptional_line = check_loading(
        135.0, pr08, state="exceptional", element_class="ElmLne"
    )
    exceptional_transformer = check_loading(
        105.0, pr08, state="exceptional", element_class="ElmTr2"
    )
    assert exceptional_line["ok"] and exceptional_line["limit_pct"] == 135.0
    assert exceptional_transformer["ok"]
    assert exceptional_transformer["limit_pct"] == 105.0
    assert not check_loading(105.01, pr08, state="exceptional", element_class="ElmTr2")[
        "ok"
    ]


def test_planning_screen_is_preventive_and_not_normative(pr08):
    criteria = operating_criteria_for(pr08, state=OperationalState.PLANNING_SCREEN)
    assert criteria.loading_line_max == 80.0
    assert criteria.loading_transformer_max == 80.0
    assert not criteria.normative
    result = check_loading(81.0, pr08, state="planning_screen")
    assert not result["ok"]
    assert not result["normative"]


def test_dynamic_contingency_voltage_duration_boundary(pr08):
    criteria = pr08.criteria(OperationalState.DYNAMIC_CONTINGENCY)
    assert criteria.dynamic_voltage == DynamicVoltageCriteria(
        threshold_pu=0.80,
        max_duration_below_s=1.0,
        note="La tension no debe permanecer por debajo de 0.80 pu por mas de 1 s",
    )
    assert check_dynamic_voltage(0.79, 1.0, pr08)["ok"]
    failed = check_dynamic_voltage(0.79, 1.0001, pr08)
    assert not failed["ok"]
    assert failed["data_complete"]
    assert failed["threshold_pu"] == 0.80
    assert failed["max_duration_below_s"] == 1.0
    assert failed["violations"]
    # Si nunca se cruza el umbral, la duracion informada no genera violacion.
    assert check_dynamic_voltage(0.80, 2.0, pr08)["ok"]


def test_exceptional_dynamic_criterion_requires_recovery_voltage(pr08):
    missing = check_dynamic_voltage(0.84, 0.70, pr08, state="exceptional")
    assert not missing["ok"]
    assert not missing["data_complete"]
    assert missing["post_event_min_pu"] == 0.90

    accepted = check_dynamic_voltage(
        0.84,
        0.70,
        pr08,
        state="exceptional",
        post_event_u_pu=0.90,
    )
    assert accepted["ok"]
    assert accepted["threshold_pu"] == 0.85
    assert accepted["max_duration_below_s"] == 0.70

    too_long = check_dynamic_voltage(
        0.84,
        0.7001,
        pr08,
        state="exceptional",
        post_event_u_pu=0.91,
    )
    no_recovery = check_dynamic_voltage(
        0.86,
        0.0,
        pr08,
        state="exceptional",
        post_event_u_pu=0.899,
    )
    assert not too_long["ok"]
    assert not no_recovery["ok"]
    assert no_recovery["post_event_ok"] is False


def test_dynamic_check_rejects_non_dynamic_states_and_invalid_inputs(pr08):
    with pytest.raises(ValueError, match="no dynamic voltage criteria"):
        check_dynamic_voltage(0.9, 0.1, pr08, state="normal")
    with pytest.raises(ValueError, match="non-negative"):
        check_dynamic_voltage(0.7, -0.1, pr08)
    with pytest.raises(ValueError, match="finite"):
        check_dynamic_voltage(float("nan"), 0.1, pr08)


def test_state_validation_and_conflicting_legacy_flag(pr08):
    assert normalize_operational_state(" ALERT ") is OperationalState.ALERT
    with pytest.raises(ValueError, match="unknown operational state"):
        normalize_operational_state("emergency")
    with pytest.raises(ValueError, match="conflicts"):
        check_voltage(1.0, pr08, contingency=True, state="normal")


def test_evaluate_records_uses_kv_frequency_and_selected_state(pr08):
    result = evaluate_records_against_norms(
        [
            {
                "element": "B138",
                "u_pu": 1.09,
                "nominal_kv": 138.0,
                "frequency_hz": 59.3,
            },
            {"element": "L1", "class": "ElmLne", "loading_pct": 121.0},
            {"element": "T1", "class": "ElmTr2", "loading_pct": 120.0},
        ],
        pr08,
        state="contingency_n1",
    )
    assert result["operational_state"] == "contingency_n1"
    assert result["n_voltage_violations"] == 0
    assert result["n_loading_violations"] == 1
    assert result["n_frequency_violations"] == 1
    assert len(result["violations"]) == 2
    assert not result["compliant"]


def test_ieee_profile_completes_undeclared_states_without_pr08_values():
    profile = load_norms(profile="ieee_iec_planning")
    assert set(profile.states) == set(OperationalState)
    assert profile.criteria("normal").voltage_default == VoltageBand(0.95, 1.05)
    assert profile.criteria("exceptional").loading_line_max == 100.0
    assert profile.criteria("exceptional").dynamic_voltage is None
    assert profile.criteria("planning_screen").loading_line_max == 80.0


def test_profile_constructed_with_legacy_fields_still_supports_state_api():
    profile = NormProfile(
        key="legacy",
        label="legacy",
        freq_min=59.0,
        freq_max=61.0,
        v_normal=VoltageBand(0.95, 1.05),
        v_n1_default=VoltageBand(0.90, 1.10),
        loading_line_n1_max=125.0,
        loading_tr_n1_max=110.0,
        planning_screen_threshold=75.0,
    )
    assert check_voltage(0.91, profile, contingency=True)["ok"]
    assert check_loading(125.0, profile, contingency=True, element_class="ElmLne")["ok"]
    assert check_loading(110.0, profile, state="alert", element_class="ElmTr2")["ok"]
    planning = profile.criteria("planning_screen")
    assert planning.loading_line_max == 75.0
    assert planning.loading_transformer_max == 75.0


def test_value_objects_validate_invalid_ranges():
    with pytest.raises(ValueError, match="minimum voltage"):
        VoltageBand(1.1, 0.9)
    with pytest.raises(ValueError, match="minimum frequency"):
        FrequencyBand(61.0, 59.0)
    with pytest.raises(ValueError, match="cannot be negative"):
        DynamicVoltageCriteria(0.8, -1.0)
    rule = VoltageBandByKv(
        "exclusive",
        VoltageBand(0.9, 1.1),
        min_kv=100.0,
        max_kv=200.0,
        min_inclusive=False,
        max_inclusive=False,
    )
    assert not rule.matches(100.0)
    assert rule.matches(150.0)
    assert not rule.matches(200.0)
