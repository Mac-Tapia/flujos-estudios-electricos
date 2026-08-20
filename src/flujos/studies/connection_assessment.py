"""Diagnóstico de conexión de nueva carga por año / escenario.

Consume resultados consolidados de estudios tras importar la solicitud y responde:
- ¿es posible conectar?
- qué problemas ocasiona y en qué años
- qué obras se requieren (técnicas + naturaleza PIDE)
- en qué año implementar
"""

from __future__ import annotations

from typing import Any

from flujos.decision_layer.pide import (
    PIDE_AMPLIACION,
    classify_pide,
    enrich_candidates_with_pide,
    suggest_implementation_year,
)
from flujos.decision_layer.proposals import extract_reinforcement_candidates
from flujos.studies._helpers import extract_year as _year_from_scenario


def _scenario_violation_summary(payload: dict[str, Any]) -> dict[str, Any]:
    studies = payload if isinstance(payload, dict) else {}
    n_viol = 0
    problems: list[str] = []
    ok_studies = 0
    fail_studies = 0
    for study, res in studies.items():
        if not isinstance(res, dict):
            continue
        if res.get("ok") is False:
            fail_studies += 1
            problems.append(f"{study}: falló ({res.get('error') or res.get('message')})")
        else:
            ok_studies += 1
        for v in res.get("violations") or []:
            n_viol += 1
            problems.append(f"{study}: {v}")
        # Márgenes críticos
        summary = res.get("summary") or {}
        if study == "stability":
            m = summary.get("collapse_margin_pu")
            if isinstance(m, (int, float)) and m < 0.05:
                problems.append(f"stability: margen colapso bajo ({m})")
                n_viol += 1
        if study == "load_transfer":
            if summary.get("max_feasible_transfer_mw") == 0:
                problems.append("load_transfer: sin transferencia factible")
    return {
        "n_violations": n_viol,
        "n_ok_studies": ok_studies,
        "n_failed_studies": fail_studies,
        "problems": problems[:40],
        "connectable_raw": n_viol == 0 and fail_studies == 0,
    }


VERDICT_VIABLE = "viable"
VERDICT_VIABLE_CON_OBRAS = "viable_con_obras"
VERDICT_NO_VIABLE = "no_viable"


def diagnose_connection(
    consolidated_results: dict[str, Any],
    requests: list[dict[str, Any]],
    *,
    lead_time_years: int = 0,
) -> dict[str, Any]:
    """
    Diagnóstico por solicitud y por año.

    Verdicts:
    - viable: sin violaciones en años ≥ conexión
    - viable_con_obras: hay violaciones pero hay propuestas PIDE accionables
    - no_viable: fallos graves de estudio o sin obras que mitiguen
    """
    scenarios = consolidated_results.get("scenarios") or {}
    by_year: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for sc_name, studies in scenarios.items():
        y = _year_from_scenario(sc_name)
        if not y:
            continue
        by_year.setdefault(y, []).append((sc_name, studies if isinstance(studies, dict) else {}))

    candidates = extract_reinforcement_candidates(consolidated_results)
    pide_cands = enrich_candidates_with_pide(candidates, is_new_connection=True)

    assessments: list[dict[str, Any]] = []
    for req in requests:
        conn_year = str(req.get("year") or "")
        year_diag: list[dict[str, Any]] = []
        problem_years: list[str] = []

        years_to_check = sorted(by_year.keys())
        if conn_year:
            years_to_check = [y for y in years_to_check if y >= conn_year] or years_to_check

        for y in years_to_check:
            sc_summaries = []
            any_ok = False
            any_bad = False
            problems: list[str] = []
            for sc_name, studies in by_year.get(y, []):
                sm = _scenario_violation_summary(studies)
                sc_summaries.append({"scenario": sc_name, **sm})
                if sm["connectable_raw"]:
                    any_ok = True
                else:
                    any_bad = True
                    problems.extend(sm["problems"][:10])
            if any_bad:
                problem_years.append(y)
            year_diag.append(
                {
                    "year": y,
                    "connectable_without_works": any_ok and not any_bad,
                    "has_problems": any_bad,
                    "problems": problems[:20],
                    "scenarios": sc_summaries,
                }
            )

        # Candidatos PIDE asociados a años de la solicitud
        related = []
        for c in pide_cands:
            scs = " ".join(c.get("scenarios") or [])
            if conn_year and conn_year not in scs and conn_year not in "".join(
                str(x) for x in (c.get("problem_years") or [])
            ):
                # incluir si severity alta global
                if float(c.get("severity") or 0) < 0.5:
                    continue
            related.append(c)

        timing = suggest_implementation_year(
            list(problem_years),
            connection_year=conn_year or None,
            lead_time_years=lead_time_years,
        )

        if not problem_years:
            verdict = VERDICT_VIABLE
            verdict_note = (
                "Conexión viable sin violaciones detectadas en los años evaluados "
                "posteriores a la solicitud."
            )
            pide_nature = classify_pide(
                action=None,
                is_new_connection=True,
                needs_new_branch=False,
            )
            # Si viable, la naturaleza de la conexión en sí es ampliación de servicio
            # pero sin obras de red forzadas
            works = []
        elif related:
            verdict = VERDICT_VIABLE_CON_OBRAS
            verdict_note = (
                "Conexión posible condicionada a obras PIDE antes/en el año de "
                f"implementación sugerido ({timing.get('implement_year')})."
            )
            # Naturaleza dominante por conteo
            counts: dict[str, int] = {}
            for c in related:
                counts[c.get("pide_category", "")] = (
                    counts.get(c.get("pide_category", ""), 0) + 1
                )
            dominant = max(counts, key=lambda category: counts[category]) if counts else PIDE_AMPLIACION
            pide_nature = {
                "pide_category": dominant,
                "pide_label": {
                    "ampliacion": "Ampliación",
                    "refuerzo": "Refuerzo",
                    "mejoramiento": "Mejoramiento",
                }.get(dominant, dominant),
                "rationale": f"Categoría dominante entre {len(related)} obras propuestas.",
            }
            works = related
        else:
            verdict = VERDICT_NO_VIABLE
            verdict_note = (
                "Hay problemas en uno o más años y no se generaron obras candidatas "
                "accionables; revisar modelo, límites o datos de la solicitud."
            )
            pide_nature = classify_pide(action=None, is_new_connection=True)
            works = []

        assessments.append(
            {
                "request": req,
                "verdict": verdict,
                "verdict_note": verdict_note,
                "connection_year": conn_year,
                "years": year_diag,
                "problem_years": problem_years,
                "implementation": timing,
                "pide": pide_nature,
                "required_works": works[:30],
                "n_required_works": len(works),
            }
        )

    n_viable = sum(1 for a in assessments if a["verdict"] == VERDICT_VIABLE)
    n_obras = sum(1 for a in assessments if a["verdict"] == VERDICT_VIABLE_CON_OBRAS)
    n_no = sum(1 for a in assessments if a["verdict"] == VERDICT_NO_VIABLE)

    return {
        "ok": True,
        "study": "connection_assessment",
        "n_requests": len(assessments),
        "n_viable": n_viable,
        "n_viable_con_obras": n_obras,
        "n_no_viable": n_no,
        "assessments": assessments,
        "pide_catalog": pide_cands[:80],
        "summary": {
            "n_requests": len(assessments),
            "n_viable": n_viable,
            "n_viable_con_obras": n_obras,
            "n_no_viable": n_no,
            "n_pide_works": len(pide_cands),
            "note": (
                "Diagnóstico post-estudios: viabilidad de conexión, problemas por año, "
                "obras y naturaleza PIDE (refuerzo / ampliación / mejoramiento)."
            ),
        },
    }


__all__ = [
    "VERDICT_VIABLE",
    "VERDICT_VIABLE_CON_OBRAS",
    "VERDICT_NO_VIABLE",
    "diagnose_connection",
]
