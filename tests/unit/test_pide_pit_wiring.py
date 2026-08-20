"""Cableado de datos PIDE/PIT (no criterios regulatorios).

Estos tests NO validan la tipología MINEM/Osinergmin contra literatura — esa
clasificación es normativa, no un algoritmo que la literatura mejore (ver
docs/bibliography.md #85-94). Lo que fijan es que la información que el
pipeline ya produce llegue efectivamente a `classify_pide` / `classify_pit`
y que ambos dominios interpreten las mismas acciones de la misma forma.
"""

from __future__ import annotations

from flujos.decision_layer.investment_plans import enrich_candidates_for_plans
from flujos.decision_layer.pide import (
    NEW_BRANCH_ACTIONS,
    classify_pide,
    enrich_candidates_with_pide,
)
from flujos.decision_layer.pit import classify_pit, enrich_candidates_with_pit


def _candidate(**over):
    base = {
        "element": "LN-01",
        "action": "reroute",
        "loading_pct": 40.0,
        "studies": ["load_flow"],
        "scenarios": ["Escenario 2028"],
    }
    base.update(over)
    return base


def test_reliability_issue_parameter_discriminates():
    """Caso donde `reliability_issue` decide por sí solo (contexto de conexión
    nueva, acción sin obra de red y sin sobrecarga): con confiabilidad la rama
    de calidad de suministro gana a la rama residual de ampliación."""
    base = {"action": "reroute", "loading_pct": 40.0, "is_new_connection": True}
    assert classify_pide(**base, reliability_issue=False)["pide_category"] == "ampliacion"
    con_conf = classify_pide(**base, reliability_issue=True)
    assert con_conf["pide_category"] == "mejoramiento"
    assert "confiabilidad" in con_conf["rationale"].lower()


def test_reliability_origin_reaches_classifier():
    """Regresión del parámetro muerto: `proposals` deja el origen del candidato
    en `studies`, y ese dato debe llegar a classify_pide. Antes nunca se
    pasaba, así que ningún candidato podía clasificarse por confiabilidad."""
    con_conf = enrich_candidates_with_pide(
        [_candidate(studies=["reliability"])], is_new_connection=True
    )[0]
    sin_conf = enrich_candidates_with_pide(
        [_candidate(studies=["load_flow"])], is_new_connection=True
    )[0]

    assert con_conf["pide_category"] == "mejoramiento"
    assert sin_conf["pide_category"] == "ampliacion"


def test_capacity_origin_is_refuerzo_regardless_of_reliability():
    """La sobrecarga térmica sigue teniendo precedencia sobre confiabilidad:
    el cableado nuevo no altera el orden de criterios ya existente."""
    enriched = enrich_candidates_with_pide(
        [_candidate(loading_pct=95.0, studies=["load_flow", "reliability"])]
    )[0]
    assert enriched["pide_category"] == "refuerzo"


def test_new_line_treated_as_new_branch_in_both_domains():
    """Regresión: "new_line" era obra nueva en PIT pero no en PIDE."""
    assert "new_line" in NEW_BRANCH_ACTIONS

    candidate = {"element": "LN-NUEVA", "action": "new_line", "studies": ["load_flow"]}
    (pide,) = enrich_candidates_with_pide([candidate])
    (pit,) = enrich_candidates_with_pit([candidate])

    assert pide["pide_category"] == "ampliacion"
    assert pit["pit_nature"] == "expansion"


def test_pide_default_matches_plans_entrypoint():
    """El mismo catálogo debe clasificarse igual por ambas puertas de entrada:
    enrich_candidates_with_pide(...) y enrich_candidates_for_plans(...)."""
    candidates = [
        {"element": "TR-1", "action": "", "loading_pct": 92.0, "studies": ["load_flow"]}
    ]
    (directo,) = enrich_candidates_with_pide(candidates)
    (via_plans,) = enrich_candidates_for_plans(candidates, domain="distribution")
    assert directo["pide_category"] == via_plans["pide_category"] == "refuerzo"


def test_connection_assessment_context_still_ampliacion():
    """El default cambió a False, pero connection_assessment pasa True
    explícitamente y debe seguir dando ampliación."""
    candidates = [{"element": "SE-NUEVA", "action": "", "studies": []}]
    (enriched,) = enrich_candidates_with_pide(candidates, is_new_connection=True)
    assert enriched["pide_category"] == "ampliacion"


def test_implementation_year_derived_from_scenarios():
    candidates = [
        {
            "element": "LN-02",
            "action": "uprate",
            "loading_pct": 110.0,
            "studies": ["load_flow"],
            "scenarios": ["Escenario 2031", "Escenario 2028"],
        }
    ]
    (enriched,) = enrich_candidates_with_pide(candidates)
    assert enriched["first_problem_year"] == 2028
    assert enriched["implement_year"] == 2028


def test_pit_voltage_support_is_compensation():
    pit = classify_pit(action="voltage_support", voltage_issue=True)
    assert pit["pit_element"] == "compensacion"
