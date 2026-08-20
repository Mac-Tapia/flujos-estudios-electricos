"""
Capa de decisión multiobjetivo / multicriterio.

Consume resultados exportados del bridge — NO llama a la API de PowerFactory.
NO incluye MADRL (HAPPO, MAAC, MASAC, MATD3) ni Gym/PettingZoo.

Pipeline canónico (literatura): NSGA-II → TOPSIS/VIKOR.
Ver docs/bibliography.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from flujos.contracts import FINAL_STATUSES, StudyStatus, infer_status

Technique = Literal["ml", "cnn", "gnn", "evolutionary", "generative"]
McdmMethod = Literal["weights", "pareto", "topsis", "vikor", "confirm_with_user"]
WeightMethod = Literal["equal", "explicit", "critic", "entropy", "ahp"]
PipelineMode = Literal["direct", "nsga2_topsis", "nsga2_vikor"]
RankingMode = Literal["complete", "preliminary"]

DEFAULT_TECHNIQUES: list[Technique] = [
    "ml",
    "cnn",
    "gnn",
    "evolutionary",
    "generative",
]

DEFAULT_CRITERIA: tuple[str, ...] = (
    "load_flow",
    "short_circuit",
    "reliability",
    "stability",
    "protection_coordination",
    "network_planning_optimization",
    "substation_siting",
    "load_transfer",
)


@dataclass
class DecisionConfig:
    """Configuración de la capa de decisión."""

    techniques: list[Technique] = field(
        default_factory=lambda: list(DEFAULT_TECHNIQUES)
    )
    mcdm_method: McdmMethod = "weights"
    weight_method: WeightMethod = "equal"
    criterion_weights: dict[str, float] = field(default_factory=dict)
    ahp_pairwise: list[list[float]] | None = None
    study_criteria: tuple[str, ...] = DEFAULT_CRITERIA
    topology: dict[str, Any] | None = None
    # direct: MCDM sobre escenarios; nsga2_*: evolutionary → rank pesos → MCDM
    pipeline_mode: PipelineMode = "direct"
    # complete exige todos los criterios en todos los escenarios. El modo
    # preliminary debe habilitarse de forma explícita junto con un umbral.
    ranking_mode: RankingMode = "complete"
    minimum_criteria_coverage: float | None = None
    # Filas cargadas desde economics.load_economic_catalog. Nunca se completa
    # automáticamente con el proxy de optimización.
    economic_catalog: list[dict[str, Any]] | None = None


class DecisionLayerNotConfigured(RuntimeError):
    """Se intentó usar la capa sin confirmar técnicas / método MCDM."""


def require_configured(cfg: DecisionConfig) -> None:
    if cfg.mcdm_method == "confirm_with_user" or not cfg.techniques:
        raise DecisionLayerNotConfigured(
            "La capa de decisión requiere confirmación del usuario.\n"
            "Indique: (1) qué técnicas usar (ml, cnn, gnn, evolutionary, generative)\n"
            "y (2) cómo combinar los criterios de estudio (weights, pareto, topsis, vikor).\n"
            "Luego configure DecisionConfig y vuelva a ejecutar."
        )
    if cfg.ranking_mode not in {"complete", "preliminary"}:
        raise DecisionLayerNotConfigured(
            "ranking_mode debe ser 'complete' o 'preliminary'."
        )
    if not cfg.study_criteria:
        raise DecisionLayerNotConfigured(
            "La capa de decisión requiere al menos un criterio de estudio."
        )
    if len(set(cfg.study_criteria)) != len(cfg.study_criteria):
        raise DecisionLayerNotConfigured(
            "study_criteria contiene criterios duplicados; cada criterio debe ser único."
        )
    if cfg.ranking_mode == "preliminary":
        threshold = cfg.minimum_criteria_coverage
        if threshold is None:
            raise DecisionLayerNotConfigured(
                "ranking_mode='preliminary' requiere configurar "
                "minimum_criteria_coverage explícitamente."
            )
        if not 0.0 < threshold <= 1.0:
            raise DecisionLayerNotConfigured(
                "minimum_criteria_coverage debe estar en el intervalo (0, 1]."
            )


def build_criteria_matrix(consolidated_results: dict[str, Any]) -> dict[str, Any]:
    """
    Construye matriz escenario × criterio a partir de resultados exportados.
    """
    matrix: dict[str, dict[str, Any]] = {}
    for scenario, studies in (consolidated_results.get("scenarios") or {}).items():
        row: dict[str, Any] = {}
        for study, payload in (studies or {}).items():
            if not _has_minimum_study_contract(payload):
                continue
            assert isinstance(payload, dict)
            row[study] = {
                "ok": payload.get("ok"),
                "status": infer_status(payload).value,
                "status_explicit": payload.get("status") in FINAL_STATUSES,
                "n_violations": len(payload.get("violations") or []),
                "n_records": len(payload.get("records") or []),
                "data_quality": payload.get("data_quality"),
                "summary": payload.get("summary"),
                "contract_valid": True,
            }
        matrix[scenario] = row
    return {
        "project": consolidated_results.get("project"),
        "criteria_matrix": matrix,
    }


def _has_minimum_study_contract(payload: Any) -> bool:
    """Evita interpretar ``{}`` o placeholders como estudios ejecutados."""
    if not isinstance(payload, dict):
        return False
    if "status" not in payload and "ok" not in payload:
        return False
    return isinstance(payload.get("records"), list) and isinstance(
        payload.get("violations"), list
    )


def _cell_observed(cell: Any) -> bool:
    return isinstance(cell, dict) and cell.get("contract_valid") is True


def _cell_rankable(cell: Any) -> bool:
    if not _cell_observed(cell):
        return False
    return cell.get("status") in {
        StudyStatus.SUCCESS.value,
        StudyStatus.PARTIAL.value,
    }


def _cell_complete(cell: Any) -> bool:
    if (
        not _cell_observed(cell)
        or cell.get("status") != StudyStatus.SUCCESS.value
        or cell.get("status_explicit") is not True
    ):
        return False
    quality = cell.get("data_quality")
    return isinstance(quality, dict) and quality.get("complete") is True


def assess_criteria_coverage(
    criteria_matrix: dict[str, Any],
    *,
    study_criteria: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Mide evidencia observada, rankeable y completa sin imputarla."""
    raw_matrix = criteria_matrix.get("criteria_matrix") or {}
    criteria = list(study_criteria or DEFAULT_CRITERIA)
    scenarios = list(raw_matrix)
    n_scenarios = len(scenarios)

    per_scenario: dict[str, Any] = {}
    per_criterion: dict[str, Any] = {}
    observed_cells = 0

    for scenario in scenarios:
        row = raw_matrix.get(scenario)
        observed = [
            criterion
            for criterion in criteria
            if isinstance(row, dict) and _cell_observed(row.get(criterion))
        ]
        rankable = [
            criterion
            for criterion in criteria
            if isinstance(row, dict) and _cell_rankable(row.get(criterion))
        ]
        complete_cells = [
            criterion
            for criterion in criteria
            if isinstance(row, dict) and _cell_complete(row.get(criterion))
        ]
        missing = [criterion for criterion in criteria if criterion not in observed]
        observed_cells += len(observed)
        per_scenario[scenario] = {
            "observed_criteria": observed,
            "missing_criteria": missing,
            "observed_count": len(observed),
            "ratio": len(observed) / len(criteria) if criteria else 0.0,
            "rankable_criteria": rankable,
            "complete_criteria": complete_cells,
        }

    comparable: list[str] = []
    complete_criteria: list[str] = []
    for criterion in criteria:
        observed_scenarios = [
            scenario
            for scenario in scenarios
            if isinstance(raw_matrix.get(scenario), dict)
            and _cell_observed(raw_matrix[scenario].get(criterion))
        ]
        rankable_scenarios = [
            scenario
            for scenario in scenarios
            if isinstance(raw_matrix.get(scenario), dict)
            and _cell_rankable(raw_matrix[scenario].get(criterion))
        ]
        complete_scenarios = [
            scenario
            for scenario in scenarios
            if isinstance(raw_matrix.get(scenario), dict)
            and _cell_complete(raw_matrix[scenario].get(criterion))
        ]
        missing_scenarios = [
            scenario for scenario in scenarios if scenario not in observed_scenarios
        ]
        non_rankable_scenarios = [
            scenario for scenario in scenarios if scenario not in rankable_scenarios
        ]
        incomplete_scenarios = [
            scenario for scenario in scenarios if scenario not in complete_scenarios
        ]
        if n_scenarios > 0 and not non_rankable_scenarios:
            comparable.append(criterion)
        if n_scenarios > 0 and not incomplete_scenarios:
            complete_criteria.append(criterion)
        per_criterion[criterion] = {
            "observed_scenarios": observed_scenarios,
            "missing_scenarios": missing_scenarios,
            "observed_count": len(observed_scenarios),
            "ratio": len(observed_scenarios) / n_scenarios if n_scenarios else 0.0,
            "rankable_scenarios": rankable_scenarios,
            "non_rankable_scenarios": non_rankable_scenarios,
            "complete_scenarios": complete_scenarios,
            "incomplete_scenarios": incomplete_scenarios,
        }

    expected_cells = n_scenarios * len(criteria)
    ratio = observed_cells / expected_cells if expected_cells else 0.0
    comparable_ratio = len(comparable) / len(criteria) if criteria else 0.0
    return {
        "required_criteria": criteria,
        "scenario_count": n_scenarios,
        "expected_cells": expected_cells,
        "observed_cells": observed_cells,
        "ratio": ratio,
        "comparable_criteria": comparable,
        "comparable_count": len(comparable),
        "comparable_ratio": comparable_ratio,
        "complete_criteria": complete_criteria,
        "complete_criteria_count": len(complete_criteria),
        "missing_or_noncomparable_criteria": [
            criterion for criterion in criteria if criterion not in comparable
        ],
        "missing_or_incomplete_criteria": [
            criterion for criterion in criteria if criterion not in complete_criteria
        ],
        "complete": bool(n_scenarios and len(complete_criteria) == len(criteria)),
        "per_scenario": per_scenario,
        "per_criterion": per_criterion,
    }


def _raw_cost(payload: dict[str, Any], *, criterion: str | None = None) -> float:
    """Costo bruto: violaciones + métricas de estudio + penalización por fallo."""
    n_viol = float(len(payload.get("violations") or []))
    if "n_violations" in payload and not payload.get("violations"):
        n_viol = float(payload.get("n_violations") or 0)
    status = infer_status(payload)
    fail = {
        StudyStatus.SUCCESS: 0.0,
        StudyStatus.PARTIAL: 2.0,
        StudyStatus.NOT_APPLICABLE: 0.0,
        StudyStatus.NOT_AVAILABLE: 7.5,
        StudyStatus.FAILED: 10.0,
    }[status]
    summary_raw = payload.get("summary")
    summary: dict[str, Any] = summary_raw if isinstance(summary_raw, dict) else {}
    extra = 0.0

    if criterion == "reliability":
        # ENS (MWh) + composiciones críticas
        ens = summary.get("state_ens_mwh")
        if isinstance(ens, (int, float)):
            extra += float(ens) / 100.0  # escala suave
        n_crit = summary.get("n_critical_compositions")
        if isinstance(n_crit, (int, float)):
            extra += float(n_crit)
    elif criterion == "stability":
        # Menor margen de colapso → mayor costo
        margin_pu = summary.get("collapse_margin_pu")
        if isinstance(margin_pu, (int, float)):
            extra += 1.0 / max(float(margin_pu), 1e-3)
        else:
            # Fallback desde voltage_stability anidado en summary-less payloads
            vs = payload.get("voltage_stability") if isinstance(payload, dict) else None
            if isinstance(vs, dict):
                m = vs.get("collapse_margin_pu")
                if isinstance(m, (int, float)):
                    extra += 1.0 / max(float(m), 1e-3)
    elif criterion == "substation_siting":
        imb = summary.get("imbalance_pct")
        if isinstance(imb, (int, float)):
            extra += float(imb) / 10.0
    elif criterion == "load_transfer":
        # Menor capacidad de transferencia factible → peor
        max_mw = summary.get("max_feasible_transfer_mw")
        if isinstance(max_mw, (int, float)):
            extra += 1.0 / max(float(max_mw), 1e-3)
        else:
            extra += 5.0

    return n_viol + fail + extra


def numeric_scores(
    criteria_matrix: dict[str, Any],
    *,
    study_criteria: tuple[str, ...] | None = None,
) -> dict[str, dict[str, float]]:
    """
    Convierte matriz de criterios en costos normalizados [0, 1] por escenario.

    Menor costo = mejor desempeño del estudio.
    """
    raw_matrix = criteria_matrix.get("criteria_matrix") or {}
    criteria = list(study_criteria or DEFAULT_CRITERIA)

    raw: dict[str, dict[str, float]] = {}
    for scenario, row in raw_matrix.items():
        raw[scenario] = {}
        for c in criteria:
            payload = row.get(c) if isinstance(row, dict) else None
            if isinstance(payload, dict) and _cell_rankable(payload):
                raw[scenario][c] = _raw_cost(payload, criterion=c)

    scores: dict[str, dict[str, float]] = {s: {} for s in raw}
    for c in criteria:
        observed_scenarios = [s for s in raw if c in raw[s]]
        vals = [raw[s][c] for s in observed_scenarios]
        lo, hi = (min(vals), max(vals)) if vals else (0.0, 1.0)
        span = hi - lo
        for s in observed_scenarios:
            if span <= 1e-12:
                # Una columna observada y constante no discrimina alternativas.
                # Se conserva como costo nulo/alto según su valor bruto, nunca
                # como el antiguo 0.5 que también ocultaba datos ausentes.
                scores[s][c] = 0.0 if vals and abs(vals[0]) <= 1e-12 else 1.0
            else:
                scores[s][c] = (raw[s][c] - lo) / span
    return scores


def _resolve_cfg_weights(
    cfg: DecisionConfig,
    scores: dict[str, dict[str, float]],
    criteria: list[str],
) -> dict[str, Any]:
    from flujos.decision_layer.mcdm import resolve_weights

    method = cfg.weight_method
    if cfg.criterion_weights and method == "equal":
        method = "explicit"
    return resolve_weights(
        method,
        criteria,
        scenario_scores=scores,
        explicit=cfg.criterion_weights or None,
        ahp_pairwise=cfg.ahp_pairwise,
    )


def run_decision_layer(
    consolidated_results: dict[str, Any],
    cfg: DecisionConfig | None = None,
) -> dict[str, Any]:
    """
    Pipeline: matriz → scores → pesos (AHP/CRITIC/…) → técnicas → MCDM.

    Con `pipeline_mode="nsga2_topsis"` o `"nsga2_vikor"`:
      evolutionary (frente de pesos) → rank_weight_candidates → ranking de escenarios
      con los mejores pesos (patrón literatura NSGA-II → TOPSIS).
    """
    cfg = cfg or DecisionConfig()
    require_configured(cfg)

    built = build_criteria_matrix(consolidated_results)
    coverage = assess_criteria_coverage(built, study_criteria=cfg.study_criteria)
    validation_error: dict[str, Any] | None = None
    if coverage["scenario_count"] == 0:
        validation_error = {
            "code": "invalid_due_to_missing_scenarios",
            "message": "No hay escenarios disponibles para construir un ranking.",
        }
    elif cfg.ranking_mode == "complete" and not coverage["complete"]:
        missing = ", ".join(coverage["missing_or_incomplete_criteria"])
        validation_error = {
            "code": "invalid_due_to_missing_criteria",
            "message": (
                "Ranking completo rechazado: faltan criterios o no terminaron con "
                f"evidencia completa en uno o más escenarios ({missing}). Use datos "
                "completos o habilite "
                "ranking_mode='preliminary' con un umbral explícito."
            ),
        }
    elif cfg.ranking_mode == "preliminary":
        threshold = float(cfg.minimum_criteria_coverage or 0.0)
        if coverage["comparable_ratio"] + 1e-12 < threshold:
            validation_error = {
                "code": "invalid_due_to_insufficient_criteria_coverage",
                "message": (
                    "Ranking preliminar rechazado: cobertura comparable "
                    f"{coverage['comparable_ratio']:.1%} menor que el mínimo "
                    f"configurado {threshold:.1%}."
                ),
            }

    if validation_error is not None:
        return _invalid_decision_result(
            built,
            cfg,
            coverage=coverage,
            error=validation_error,
        )

    criteria = (
        list(cfg.study_criteria)
        if cfg.ranking_mode == "complete"
        else list(coverage["comparable_criteria"])
    )
    scores = numeric_scores(built, study_criteria=tuple(criteria))
    weight_info = _resolve_cfg_weights(cfg, scores, criteria)
    weights = weight_info["weights"]

    technique_outputs: dict[str, Any] = {}

    if "ml" in cfg.techniques:
        from flujos.decision_layer.ml import fit_predictor, predict

        model = fit_predictor(
            built, scenario_scores=scores, weights=weights, criteria=criteria
        )
        technique_outputs["ml"] = predict(model, built, scenario_scores=scores)

    if "cnn" in cfg.techniques:
        from flujos.decision_layer.cnn import run_cnn_agent

        technique_outputs["cnn"] = run_cnn_agent(
            scenario_scores=scores, criteria=criteria
        )

    if "gnn" in cfg.techniques:
        from flujos.decision_layer.gnn import run_gnn_agent

        technique_outputs["gnn"] = run_gnn_agent(
            scenario_scores=scores,
            topology=cfg.topology,
            criteria=criteria,
        )

    evo_out: dict[str, Any] | None = None
    if "evolutionary" in cfg.techniques or cfg.pipeline_mode.startswith("nsga2_"):
        from flujos.decision_layer.evolutionary import (
            run_evolutionary_search,
            run_plan_search,
        )

        evo_out = run_evolutionary_search(
            built, scenario_scores=scores, criteria=criteria
        )
        if "evolutionary" in cfg.techniques:
            # NSGA-II sobre planes de refuerzo (cromosoma binario de activos)
            plan_out = run_plan_search(consolidated_results)
            technique_outputs["evolutionary"] = {
                **evo_out,
                "reinforcement_plans": plan_out,
            }

    if "generative" in cfg.techniques:
        from flujos.decision_layer.generative import (
            generate_candidates,
            generate_reinforcement_proposals,
        )
        from flujos.decision_layer.proposals import extract_reinforcement_candidates

        catalog = extract_reinforcement_candidates(consolidated_results)
        proposals = generate_reinforcement_proposals(
            consolidated_results, catalog=catalog
        )
        # Fallback de pesos (compat) + propuestas accionables
        technique_outputs["generative"] = {
            "weight_candidates": generate_candidates(
                built,
                scenario_scores=scores,
                weights=weights,
                criteria=criteria,
            ),
            "reinforcement_catalog": catalog,
            "reinforcement_proposals": proposals,
        }

    from flujos.decision_layer.mcdm import apply_mcdm, rank_weight_candidates

    pipeline_meta: dict[str, Any] = {"mode": cfg.pipeline_mode}
    effective_weights = dict(weights)
    mcdm_method = cfg.mcdm_method

    if cfg.pipeline_mode in {"nsga2_topsis", "nsga2_vikor"}:
        if evo_out is None:
            from flujos.decision_layer.evolutionary import run_evolutionary_search

            evo_out = run_evolutionary_search(
                built, scenario_scores=scores, criteria=criteria
            )
        post_method = "vikor" if cfg.pipeline_mode == "nsga2_vikor" else "topsis"
        ranked = rank_weight_candidates(
            evo_out.get("pareto_weights") or [],
            scores,
            criteria,
            mcdm_method=post_method,
        )
        if ranked.get("best_weights"):
            effective_weights = ranked["best_weights"]
        # Ranking final de escenarios con pesos elegidos del frente
        mcdm_method = "topsis" if post_method == "topsis" else "vikor"
        pipeline_meta["weight_selection"] = ranked
        pipeline_meta["selected_weights"] = effective_weights

    mcdm = apply_mcdm(
        mcdm_method,
        built,
        weights=effective_weights,
        scenario_scores=scores,
    )

    return {
        "project": built.get("project"),
        "valid": True,
        "status": "preliminary" if cfg.ranking_mode == "preliminary" else "valid",
        "error": None,
        "criteria_coverage": coverage,
        "config": {
            "techniques": list(cfg.techniques),
            "mcdm_method": cfg.mcdm_method,
            "weight_method": weight_info.get("method"),
            "criterion_weights": effective_weights,
            "study_criteria": list(cfg.study_criteria),
            "active_criteria": criteria,
            "pipeline_mode": cfg.pipeline_mode,
            "ranking_mode": cfg.ranking_mode,
            "minimum_criteria_coverage": cfg.minimum_criteria_coverage,
            "economic_catalog_entries": len(cfg.economic_catalog or []),
        },
        "weight_info": weight_info,
        "criteria_matrix": built.get("criteria_matrix"),
        "numeric_scores": scores,
        "techniques": technique_outputs,
        "pipeline": pipeline_meta,
        "mcdm": mcdm,
        "ranking": mcdm.get("ranking") or [],
        "solution_proposals": _collect_solution_proposals(
            technique_outputs, economic_catalog=cfg.economic_catalog
        ),
    }


def _invalid_decision_result(
    built: dict[str, Any],
    cfg: DecisionConfig,
    *,
    coverage: dict[str, Any],
    error: dict[str, Any],
) -> dict[str, Any]:
    """Devuelve un diagnóstico serializable sin fabricar un ranking."""
    return {
        "project": built.get("project"),
        "valid": False,
        "status": error["code"],
        "error": error,
        "criteria_coverage": coverage,
        "config": {
            "techniques": list(cfg.techniques),
            "mcdm_method": cfg.mcdm_method,
            "weight_method": cfg.weight_method,
            "criterion_weights": {},
            "study_criteria": list(cfg.study_criteria),
            "active_criteria": [],
            "pipeline_mode": cfg.pipeline_mode,
            "ranking_mode": cfg.ranking_mode,
            "minimum_criteria_coverage": cfg.minimum_criteria_coverage,
            "economic_catalog_entries": len(cfg.economic_catalog or []),
        },
        "weight_info": {},
        "criteria_matrix": built.get("criteria_matrix"),
        "numeric_scores": {},
        "techniques": {},
        "pipeline": {"mode": cfg.pipeline_mode, "executed": False},
        "mcdm": {
            "method": cfg.mcdm_method,
            "ranking": [],
            "utilities": {},
            "error": error,
        },
        "ranking": [],
        "solution_proposals": {},
    }


def _collect_solution_proposals(
    technique_outputs: dict[str, Any],
    *,
    economic_catalog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resume propuestas accionables + clasificación de proyectos PIDE/PIT."""
    from flujos.decision_layer.economics import (
        attach_economic_readiness,
        merge_economic_catalog,
        summarize_investment_readiness,
    )
    from flujos.decision_layer.investment_plans import (
        PLAN_DEFINITIONS,
        STUDY_TO_INVESTMENT_PLAN,
        classify_project,
        enrich_candidates_for_plans,
    )
    from flujos.decision_layer.pide import enrich_candidates_with_pide
    from flujos.decision_layer.pit import enrich_candidates_with_pit
    from flujos.geo import export_plan_geography
    from flujos.norms import load_norms

    gen = technique_outputs.get("generative") or {}
    evo = technique_outputs.get("evolutionary") or {}
    plans = (evo.get("reinforcement_plans") or {}).get("best_plan")
    proposals = (gen.get("reinforcement_proposals") or {}).get("proposals") or []
    raw_catalog = list(gen.get("reinforcement_catalog") or [])
    catalog = (
        merge_economic_catalog(raw_catalog, economic_catalog)
        if economic_catalog is not None
        else [attach_economic_readiness(candidate) for candidate in raw_catalog]
    )
    pide_catalog = enrich_candidates_with_pide(catalog, is_new_connection=False)
    pit_catalog = enrich_candidates_with_pit(catalog)
    catalog_by_key = {
        (str(candidate.get("element") or ""), str(candidate.get("action") or "")): candidate
        for candidate in catalog
    }

    def enrich_action(action: dict[str, Any]) -> dict[str, Any]:
        key = (str(action.get("element") or ""), str(action.get("action") or ""))
        source = catalog_by_key.get(key) or {}
        merged_action = {**source, **action}
        if economic_catalog is not None:
            return merge_economic_catalog([merged_action], economic_catalog)[0]
        return attach_economic_readiness(merged_action)

    def enrich_proposal(proposal: dict[str, Any]) -> dict[str, Any]:
        actions = [enrich_action(action) for action in proposal.get("actions") or []]
        return {
            **proposal,
            "actions": actions,
            "investment_readiness": summarize_investment_readiness(actions),
            "investment_semantics": {
                "investment_field_is_proxy": True,
                "proxy_unit": "dimensionless",
            },
        }

    proposals = [enrich_proposal(proposal) for proposal in proposals[:5]]
    norms = load_norms()
    geo_info: dict[str, Any] = {}
    if plans and (plans.get("actions") or []):
        geo_info = export_plan_geography(plans, stem="best_evolutionary_plan")
        actions = []
        for a in plans.get("actions") or []:
            enriched_action = enrich_action(a)
            classified = classify_project(
                action=str(enriched_action.get("action") or ""),
                domain="auto",
                loading_pct=enriched_action.get("loading_pct")
                if isinstance(enriched_action.get("loading_pct"), (int, float))
                else None,
                un_kv=enriched_action.get("un_kv")
                if isinstance(enriched_action.get("un_kv"), (int, float))
                else None,
            )
            actions.append({**enriched_action, **classified})
        plans = {
            **plans,
            "actions": actions,
            "investment_readiness": summarize_investment_readiness(actions),
            "investment_semantics": {
                "investment_field_is_proxy": True,
                "proxy_unit": "dimensionless",
            },
        }
    return {
        "best_evolutionary_plan": plans,
        "top_generative_proposals": proposals,
        "n_catalog": (gen.get("reinforcement_proposals") or {}).get("catalog_size")
        or len(catalog),
        "pide_catalog": pide_catalog[:40],
        "pit_catalog": pit_catalog[:40],
        "investment_plans": {
            "definitions": PLAN_DEFINITIONS,
            "study_mapping": dict(STUDY_TO_INVESTMENT_PLAN),
            "dual_enrichment": enrich_candidates_for_plans(catalog[:5], domain="auto"),
            "readiness": summarize_investment_readiness(catalog),
            "proxy_policy": (
                "investment_proxy es adimensional y no puede usarse como CAPEX, "
                "presupuesto ni moneda."
            ),
        },
        "norms": {
            "profile": norms.key,
            "label": norms.label,
            "references": norms.references,
            "voltage_normal": {
                "min": norms.v_normal.min,
                "max": norms.v_normal.max,
            },
            "loading_normal_max_pct": norms.loading_normal_max,
        },
        "geography": geo_info,
    }


__all__ = [
    "DecisionConfig",
    "DecisionLayerNotConfigured",
    "Technique",
    "McdmMethod",
    "WeightMethod",
    "PipelineMode",
    "RankingMode",
    "DEFAULT_TECHNIQUES",
    "DEFAULT_CRITERIA",
    "require_configured",
    "build_criteria_matrix",
    "assess_criteria_coverage",
    "numeric_scores",
    "run_decision_layer",
]
