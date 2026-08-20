"""Tests de la capa de decisión (sin PowerFactory)."""

from __future__ import annotations

from flujos.decision_layer import (
    DecisionConfig,
    DecisionLayerNotConfigured,
    assess_criteria_coverage,
    build_criteria_matrix,
    numeric_scores,
    require_configured,
    run_decision_layer,
)
from flujos.decision_layer.mcdm import (
    ahp_weights,
    apply_mcdm,
    critic_weights,
    entropy_weights,
    rank_weight_candidates,
    scores_to_matrix,
    weighted_sum,
)


def _sample_results() -> dict:
    sample = {
        "project": "BD PI 25-29 SEIN-GRT - AD08",
        "scenarios": {
            "SER Alt.1": {
                "load_flow": {
                    "ok": True,
                    "records": [{"element": "B1"}],
                    "violations": [],
                },
                "short_circuit": {
                    "ok": True,
                    "records": [],
                    "violations": ["x"],
                },
                "reliability": {"ok": True, "records": [], "violations": []},
                "stability": {"ok": True, "records": [], "violations": []},
                "protection_coordination": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                },
                "network_planning_optimization": {
                    "ok": True,
                    "records": [],
                    "violations": ["plan"],
                },
                "substation_siting": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                },
                "load_transfer": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                    "summary": {"max_feasible_transfer_mw": 80.0},
                },
            },
            "SER Alt.2": {
                "load_flow": {
                    "ok": True,
                    "records": [{"element": "B1"}],
                    "violations": ["v"],
                },
                "short_circuit": {
                    "ok": True,
                    "records": [],
                    "violations": ["a", "b"],
                },
                "reliability": {
                    "ok": True,
                    "records": [],
                    "violations": ["unreliable"],
                },
                "stability": {"ok": True, "records": [], "violations": []},
                "protection_coordination": {
                    "ok": True,
                    "records": [],
                    "violations": ["p"],
                },
                "network_planning_optimization": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                },
                "substation_siting": {
                    "ok": True,
                    "records": [],
                    "violations": ["siting"],
                },
                "load_transfer": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                    "summary": {"max_feasible_transfer_mw": 40.0},
                },
            },
            "DIAGNOSTICO": {
                "load_flow": {"ok": True, "records": [], "violations": []},
                "short_circuit": {"ok": True, "records": [], "violations": []},
                "reliability": {"ok": True, "records": [], "violations": []},
                "stability": {"ok": True, "records": [], "violations": []},
                "protection_coordination": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                },
                "network_planning_optimization": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                },
                "substation_siting": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                },
                "load_transfer": {
                    "ok": True,
                    "records": [],
                    "violations": [],
                    "summary": {"max_feasible_transfer_mw": 100.0},
                },
            },
        },
    }
    for studies in sample["scenarios"].values():
        for block in studies.values():
            successful = block.get("ok") is True
            block["status"] = "success" if successful else "failed"
            block["data_quality"] = {"complete": successful}
    return sample


def _results_with_criteria(criteria: tuple[str, ...]) -> dict:
    sample = _sample_results()
    for studies in sample["scenarios"].values():
        for criterion in tuple(studies):
            if criterion not in criteria:
                del studies[criterion]
    return sample


def test_numeric_scores_normalized():
    from flujos.decision_layer import DEFAULT_CRITERIA

    built = build_criteria_matrix(_sample_results())
    scores = numeric_scores(built)
    assert "DIAGNOSTICO" in scores
    for _scenario, row in scores.items():
        assert len(row) == len(DEFAULT_CRITERIA)
        assert set(row) == set(DEFAULT_CRITERIA)
        for v in row.values():
            assert 0.0 <= v <= 1.0 + 1e-9


def test_weighted_sum_and_apply_mcdm():
    built = build_criteria_matrix(_sample_results())
    scores = numeric_scores(built)
    weights = {c: 1.0 for c in next(iter(scores.values()))}
    u = 1.0 - weighted_sum(scores["DIAGNOSTICO"], weights)
    assert u >= 0.0
    result = apply_mcdm("weights", built, weights=weights, scenario_scores=scores)
    assert result["ranking"][0] == "DIAGNOSTICO"
    assert "utilities" in result


def test_apply_mcdm_topsis_and_pareto():
    built = build_criteria_matrix(_sample_results())
    scores = numeric_scores(built)
    weights = {c: 1.0 for c in next(iter(scores.values()))}
    t = apply_mcdm("topsis", built, weights=weights, scenario_scores=scores)
    assert len(t["ranking"]) == 3
    p = apply_mcdm("pareto", built, weights=weights, scenario_scores=scores)
    assert p["pareto_scenarios"]
    assert "DIAGNOSTICO" in p["pareto_scenarios"]


def test_run_decision_layer_full_pipeline():
    cfg = DecisionConfig(mcdm_method="weights")
    out = run_decision_layer(_sample_results(), cfg)
    assert out["ranking"]
    assert out["ranking"][0] == "DIAGNOSTICO"
    assert set(out["techniques"].keys()) == {
        "ml",
        "cnn",
        "gnn",
        "evolutionary",
        "generative",
    }
    assert out["mcdm"]["method"] == "weights"
    assert out["valid"]
    assert out["criteria_coverage"]["complete"]
    assert out["techniques"]["generative"]["reinforcement_proposals"]
    assert "solution_proposals" in out


def test_run_decision_layer_blocks_unconfigured():
    cfg = DecisionConfig(techniques=[], mcdm_method="confirm_with_user")
    try:
        run_decision_layer(_sample_results(), cfg)
        assert False, "should have raised"
    except DecisionLayerNotConfigured:
        pass


def test_require_configured_defaults_ok():
    require_configured(DecisionConfig())


def test_complete_ranking_rejects_missing_criteria_without_imputation():
    results = _results_with_criteria(("load_flow",))
    built = build_criteria_matrix(results)
    scores = numeric_scores(built)

    assert all(set(row) == {"load_flow"} for row in scores.values())
    assert all(0.5 not in row.values() for row in scores.values())

    out = run_decision_layer(results, DecisionConfig(techniques=["ml"]))
    assert not out["valid"]
    assert out["status"] == "invalid_due_to_missing_criteria"
    assert out["ranking"] == []
    assert out["techniques"] == {}
    assert out["criteria_coverage"]["ratio"] == 1 / 8
    assert out["criteria_coverage"]["comparable_ratio"] == 1 / 8
    assert "Ranking completo rechazado" in out["error"]["message"]


def test_empty_placeholders_do_not_count_as_executed_studies():
    results = {
        "project": "MV Distribution Network",
        "scenarios": {
            "BASE": {criterion: {} for criterion in DecisionConfig().study_criteria},
            "ALT": {criterion: {} for criterion in DecisionConfig().study_criteria},
        },
    }
    out = run_decision_layer(results, DecisionConfig(techniques=["ml"]))
    assert out["valid"] is False
    assert out["ranking"] == []
    assert out["criteria_coverage"]["observed_cells"] == 0
    assert out["criteria_coverage"]["complete"] is False


def test_legacy_ok_blocks_are_only_eligible_for_explicit_preliminary_ranking():
    legacy = {
        "project": "MV Distribution Network",
        "scenarios": {
            scenario: {
                criterion: {"ok": True, "records": [], "violations": []}
                for criterion in DecisionConfig().study_criteria
            }
            for scenario in ("BASE", "ALT")
        },
    }

    complete = run_decision_layer(legacy, DecisionConfig(techniques=["ml"]))
    assert complete["valid"] is False
    assert complete["status"] == "invalid_due_to_missing_criteria"
    assert complete["criteria_coverage"]["complete"] is False

    preliminary = run_decision_layer(
        legacy,
        DecisionConfig(
            techniques=["ml"],
            ranking_mode="preliminary",
            minimum_criteria_coverage=1.0,
        ),
    )
    assert preliminary["valid"] is True
    assert preliminary["status"] == "preliminary"


def test_not_applicable_criterion_is_not_rankable():
    results = _results_with_criteria(("load_flow", "short_circuit"))
    results["scenarios"]["SER Alt.2"]["short_circuit"] = {
        "status": "not_applicable",
        "ok": False,
        "records": [],
        "violations": [],
    }
    coverage = assess_criteria_coverage(build_criteria_matrix(results))
    assert "short_circuit" not in coverage["comparable_criteria"]
    scores = numeric_scores(build_criteria_matrix(results))
    assert "short_circuit" not in scores["SER Alt.2"]


def test_preliminary_ranking_requires_explicit_threshold():
    cfg = DecisionConfig(
        techniques=["ml"],
        ranking_mode="preliminary",
    )
    try:
        run_decision_layer(_sample_results(), cfg)
        assert False, "should have raised"
    except DecisionLayerNotConfigured as exc:
        assert "minimum_criteria_coverage" in str(exc)


def test_preliminary_ranking_uses_only_comparable_observed_criteria():
    criteria = (
        "load_flow",
        "short_circuit",
        "reliability",
        "stability",
        "protection_coordination",
        "network_planning_optimization",
    )
    results = _results_with_criteria(criteria)
    cfg = DecisionConfig(
        techniques=["ml"],
        mcdm_method="topsis",
        weight_method="critic",
        ranking_mode="preliminary",
        minimum_criteria_coverage=0.75,
    )
    out = run_decision_layer(results, cfg)

    assert out["valid"]
    assert out["status"] == "preliminary"
    assert out["criteria_coverage"]["comparable_ratio"] == 0.75
    assert out["config"]["active_criteria"] == list(criteria)
    assert set(out["weight_info"]["weights"]) == set(criteria)
    assert "substation_siting" not in out["numeric_scores"]["DIAGNOSTICO"]
    assert out["ranking"]


def test_preliminary_ranking_rejects_coverage_below_threshold():
    results = _results_with_criteria(("load_flow",))
    out = run_decision_layer(
        results,
        DecisionConfig(
            techniques=["ml"],
            ranking_mode="preliminary",
            minimum_criteria_coverage=0.75,
        ),
    )
    assert not out["valid"]
    assert out["status"] == "invalid_due_to_insufficient_criteria_coverage"
    assert out["ranking"] == []


def test_coverage_reports_missing_cells_by_scenario_and_criterion():
    results = _sample_results()
    del results["scenarios"]["SER Alt.2"]["short_circuit"]
    coverage = assess_criteria_coverage(build_criteria_matrix(results))

    assert coverage["ratio"] == 23 / 24
    assert coverage["comparable_ratio"] == 7 / 8
    assert coverage["per_scenario"]["SER Alt.2"]["missing_criteria"] == [
        "short_circuit"
    ]
    assert coverage["per_criterion"]["short_circuit"]["missing_scenarios"] == [
        "SER Alt.2"
    ]


def test_objective_weights_use_only_observed_comparable_criteria():
    sparse_scores = {
        "A": {"observed": 0.0, "missing_in_b": 0.25},
        "B": {"observed": 1.0},
    }

    scenarios, criteria, matrix = scores_to_matrix(sparse_scores)
    assert scenarios == ["A", "B"]
    assert criteria == ["observed"]
    assert matrix == [[0.0], [1.0]]
    assert set(critic_weights(sparse_scores)) == {"observed"}
    assert set(entropy_weights(sparse_scores)) == {"observed"}

    try:
        scores_to_matrix(sparse_scores, ["observed", "missing_in_b"])
        assert False, "should have rejected an incomplete explicit matrix"
    except ValueError as exc:
        assert "no se permite imputarlos" in str(exc)


def test_actionable_reinforcement_proposals():
    """Planes accionables desde diagnóstico (cribado + NSGA-II + generativo)."""
    from flujos.decision_layer.evolutionary import run_plan_search
    from flujos.decision_layer.generative import generate_reinforcement_proposals
    from flujos.decision_layer.proposals import extract_reinforcement_candidates

    sample = _sample_results()
    # Inyectar candidatos físicos tipo network_planning / load_flow
    sample["scenarios"]["DIAGNOSTICO"]["load_flow"] = {
        "ok": True,
        "status": "success",
        "data_quality": {"complete": True},
        "records": [
            {
                "element": "L_NORTE_01",
                "class": "ElmLne",
                "loading_pct": 118.0,
                "candidate_reinforce": True,
            },
            {
                "element": "L_SUR_02",
                "class": "ElmLne",
                "loading_pct": 95.0,
                "candidate_reinforce": True,
            },
            {
                "element": "TR_CENTRO",
                "class": "ElmTr",
                "loading_pct": 132.0,
                "candidate_reinforce": True,
            },
            {"element": "BARRA_A", "class": "ElmTerm", "u_pu": 0.92},
        ],
        "violations": [
            "sobrecarga en línea L_NORTE_01: 118%",
            "tensión fuera de banda en BARRA_A: 0.92 pu",
        ],
    }
    sample["scenarios"]["DIAGNOSTICO"]["network_planning_optimization"] = {
        "ok": True,
        "status": "success",
        "data_quality": {"complete": True},
        "records": [
            {
                "element": "L_NORTE_01",
                "class": "ElmLne",
                "loading_pct": 118.0,
                "candidate_reinforce": True,
            },
            {
                "element": "TR_CENTRO",
                "class": "ElmTr",
                "loading_pct": 132.0,
                "candidate_reinforce": True,
            },
        ],
        "violations": [],
        "summary": {"n_candidates": 2},
    }

    catalog = extract_reinforcement_candidates(sample)
    assert len(catalog) >= 3
    assert any(c["action"] in {"uprate", "parallel", "replace_transformer"} for c in catalog)

    gen = generate_reinforcement_proposals(sample, catalog=catalog, top_k=5)
    assert gen["catalog_size"] >= 3
    assert gen["proposals"]
    assert gen["proposals"][0]["actions"]
    assert "element" in gen["proposals"][0]["actions"][0]

    evo = run_plan_search(sample, catalog=catalog, pop_size=16, generations=8)
    assert evo["best_plan"] is not None
    assert evo["best_plan"]["actions"]
    assert evo["n_pareto"] >= 1

    out = run_decision_layer(
        sample,
        DecisionConfig(techniques=["evolutionary", "generative"], mcdm_method="topsis"),
    )
    sp = out["solution_proposals"]
    assert sp["n_catalog"] >= 3
    assert sp["best_evolutionary_plan"]
    assert sp["top_generative_proposals"]


def test_ahp_and_critic_weights():
    criteria = [
        "load_flow",
        "short_circuit",
        "reliability",
        "stability",
        "protection_coordination",
        "network_planning_optimization",
    ]
    # Matriz AHP identidad-ish con preferencia leve → CR < 0.1
    pairwise = [
        [1, 2, 2, 1, 1, 1],
        [1 / 2, 1, 1, 1, 1, 1],
        [1 / 2, 1, 1, 1, 1, 1],
        [1, 1, 1, 1, 1, 1],
        [1, 1, 1, 1, 1, 1],
        [1, 1, 1, 1, 1, 1],
    ]
    ahp = ahp_weights(pairwise, criteria)
    assert abs(sum(ahp["weights"].values()) - 1.0) < 1e-6
    assert ahp["consistent"]

    built = build_criteria_matrix(_sample_results())
    scores = numeric_scores(built)
    cw = critic_weights(scores, criteria)
    assert abs(sum(cw.values()) - 1.0) < 1e-6
    assert set(cw) == set(criteria)


def test_vikor_and_nsga2_topsis_pipeline():
    built = build_criteria_matrix(_sample_results())
    scores = numeric_scores(built)
    weights = {c: 1.0 for c in next(iter(scores.values()))}
    v = apply_mcdm("vikor", built, weights=weights, scenario_scores=scores)
    assert len(v["ranking"]) == 3

    cfg = DecisionConfig(
        techniques=["evolutionary"],
        mcdm_method="topsis",
        weight_method="critic",
        pipeline_mode="nsga2_topsis",
    )
    out = run_decision_layer(_sample_results(), cfg)
    assert out["pipeline"]["mode"] == "nsga2_topsis"
    assert out["pipeline"]["selected_weights"]
    assert out["ranking"]
    assert "weight_selection" in out["pipeline"]

    ranked = rank_weight_candidates(
        out["techniques"]["evolutionary"]["pareto_weights"],
        scores,
        list(weights.keys()),
        mcdm_method="topsis",
    )
    assert ranked["best_weights"]


def test_pide_pit_project_classification():
    from flujos.decision_layer.investment_plans import (
        PLAN_DEFINITIONS,
        STUDY_TO_INVESTMENT_PLAN,
        classify_project,
        plans_for_study,
    )
    from flujos.decision_layer.pit import classify_pit

    assert "PIDE" in PLAN_DEFINITIONS and "PIT" in PLAN_DEFINITIONS
    assert "PIDE" in plans_for_study("demand")
    assert "PIT" in plans_for_study("stability")
    assert set(STUDY_TO_INVESTMENT_PLAN["load_flow"]) == {"PIDE", "PIT"}

    pide = classify_project(action="uprate", domain="distribution", loading_pct=95)
    assert pide["investment_plan"] == "PIDE"
    assert pide["pide_category"] == "refuerzo"

    pit = classify_pit(action="voltage_support", voltage_issue=True)
    assert pit["plan"] == "PIT"
    assert pit["pit_element"] == "compensacion"

    tx = classify_project(action="extension", domain="transmission", needs_new_branch=True)
    assert tx["investment_plan"] == "PIT"
