"""Composiciones de contingencias N-1/N-2 y enumeración de estados (Billinton/Allan).

Referencias:
- Billinton, R.; Allan, R. N. Reliability Evaluation of Power Systems.
- Contingenicas N-k evaluadas con LDF + normas COES/IEEE (contingency=True).
- Extensiones recientes (Monte Carlo, DG, common-mode failures):
  docs/bibliography.md #69-72.
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any

import numpy as np

from flujos import config as app_config
from flujos.contracts import StudyStatus
from flujos.norms import check_loading, check_voltage, load_norms
from flujos.studies._helpers import object_name, pf_attr, quick_ldf, safe_attr
from flujos.studies._helpers import system_load_mw as _system_load_mw

if TYPE_CHECKING:
    from flujos.bridge.powerfactory_bridge import PowerFactoryBridge

_LAMBDA_ATTRS = ("lam", "lambda", "failrate", "nfail", "fout")
_MTTR_ATTRS = ("mttr", "dur", "r")
_HOURS_PER_YEAR = 8760.0


def _default_comp_cfg() -> dict[str, Any]:
    return {
        "enable_n1": True,
        "enable_n2": True,
        "max_n2": 200,
        "max_elements": 80,
    }


def _default_state_cfg() -> dict[str, Any]:
    return {
        "enabled": True,
        "k_max": 2,
        "min_state_prob": 1.0e-8,
    }


def _composition_cfg() -> dict[str, Any]:
    sec = app_config.study_section("reliability")
    cfg = _default_comp_cfg()
    raw = sec.get("compositions") if isinstance(sec.get("compositions"), dict) else {}
    cfg.update(raw or {})
    return cfg


def _state_cfg() -> dict[str, Any]:
    sec = app_config.study_section("reliability")
    cfg = _default_state_cfg()
    raw = (
        sec.get("state_enumeration")
        if isinstance(sec.get("state_enumeration"), dict)
        else {}
    )
    cfg.update(raw or {})
    return cfg


def _default_mc_cfg() -> dict[str, Any]:
    return {
        "enabled": False,
        "min_years": 100,
        "max_years": 2000,
        "check_every": 50,
        "cv_threshold": 0.05,
        "seed": None,
    }


def _mc_cfg() -> dict[str, Any]:
    sec = app_config.study_section("reliability")
    cfg = _default_mc_cfg()
    raw = sec.get("monte_carlo") if isinstance(sec.get("monte_carlo"), dict) else {}
    cfg.update(raw or {})
    return cfg


def _is_in_service(obj: Any) -> bool:
    out = safe_attr(obj, "outserv")
    if out is None:
        return True
    try:
        return int(out) == 0
    except (TypeError, ValueError):
        return True


def _set_outserv(obj: Any, value: int) -> Any:
    prev = safe_attr(obj, "outserv", 0)
    try:
        obj.outserv = int(value)
    except Exception:
        pass
    return prev


def _candidate_elements(bridge: PowerFactoryBridge, max_elements: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in list(bridge.cache.lines or []):
        if not _is_in_service(line):
            continue
        items.append({"obj": line, "name": object_name(line), "class": "ElmLne"})
    for tr in list(bridge.cache.transformers or []):
        if not _is_in_service(tr):
            continue
        cls = "ElmTr2"
        try:
            cls = tr.GetClassName() or cls
        except Exception:
            pass
        items.append({"obj": tr, "name": object_name(tr), "class": cls})
    # Preferir elementos con datos de falla
    def _has_fail(it: dict[str, Any]) -> int:
        obj = it["obj"]
        for a in _LAMBDA_ATTRS:
            v = pf_attr(obj, a)
            if isinstance(v, (int, float)) and v > 0:
                return 1
        return 0

    items.sort(key=_has_fail, reverse=True)
    return items[: max(1, int(max_elements))]


_quick_ldf = quick_ldf


def _post_ldf_metrics(bridge: PowerFactoryBridge) -> dict[str, Any]:
    norms = load_norms()
    violations: list[str] = []
    u_min = None
    u_max = None
    loading_max = 0.0

    for bus in list(bridge.cache.buses or [])[:500]:
        u = pf_attr(bus, "m:u", "m:Ul")
        if not isinstance(u, (int, float)):
            continue
        uf = float(u)
        u_min = uf if u_min is None else min(u_min, uf)
        u_max = uf if u_max is None else max(u_max, uf)
        chk = check_voltage(uf, norms, contingency=True)
        if not chk["ok"]:
            violations.append(
                f"U {object_name(bus)}={uf:.4f} fuera [{chk['min']},{chk['max']}]"
            )

    for line in list(bridge.cache.lines or [])[:500]:
        ld = pf_attr(line, "c:loading", "m:loading", "loading")
        if isinstance(ld, (int, float)):
            loading_max = max(loading_max, float(ld))
            chk = check_loading(float(ld), norms, element_class="ElmLne", contingency=True)
            if not chk["ok"]:
                violations.append(
                    f"loading {object_name(line)}={ld:.1f}% > {chk['limit_pct']}%"
                )

    for tr in list(bridge.cache.transformers or [])[:300]:
        ld = pf_attr(tr, "c:loading", "m:loading", "loading")
        if isinstance(ld, (int, float)):
            loading_max = max(loading_max, float(ld))
            chk = check_loading(float(ld), norms, element_class="ElmTr2", contingency=True)
            if not chk["ok"]:
                violations.append(
                    f"loading {object_name(tr)}={ld:.1f}% > {chk['limit_pct']}%"
                )

    return {
        "converged": True,
        "n_violations": len(violations),
        "violations": violations[:30],
        "u_min": u_min,
        "u_max": u_max,
        "loading_max_pct": loading_max,
        "severity": float(len(violations)) + (0.01 * loading_max),
    }


def evaluate_composition(
    bridge: PowerFactoryBridge,
    elements: list[dict[str, Any]],
    *,
    order: int,
) -> dict[str, Any]:
    """Saca de servicio los elementos, corre LDF, restaura y reporta severidad."""
    prevs: list[tuple[Any, Any]] = []
    names = [e["name"] for e in elements]
    try:
        for e in elements:
            prevs.append((e["obj"], _set_outserv(e["obj"], 1)))
        ok = _quick_ldf(bridge)
        if not ok:
            return {
                "type": "composition",
                "order": order,
                "elements": names,
                "classes": [e["class"] for e in elements],
                "converged": False,
                "n_violations": 999,
                "violations": ["LDF no convergió bajo contingencia"],
                "u_min": None,
                "u_max": None,
                "loading_max_pct": None,
                "severity": 1000.0,
            }
        metrics = _post_ldf_metrics(bridge)
        return {
            "type": "composition",
            "order": order,
            "elements": names,
            "classes": [e["class"] for e in elements],
            **metrics,
        }
    finally:
        for obj, prev in reversed(prevs):
            try:
                obj.outserv = prev if prev is not None else 0
            except Exception:
                pass


def run_contingency_compositions(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """Genera y evalúa composiciones N-1 / N-2."""
    cfg = _composition_cfg()
    candidates = _candidate_elements(bridge, int(cfg.get("max_elements", 80)))
    records: list[dict[str, Any]] = []
    enabled = bool(cfg.get("enable_n1", True) or cfg.get("enable_n2", True))

    if not enabled:
        return {
            "ok": False,
            "enabled": False,
            "status": StudyStatus.NOT_APPLICABLE.value,
            "n_candidates": len(candidates),
            "n_compositions": 0,
            "n_critical": 0,
            "records": [],
            "top_critical": [],
        }
    if not candidates:
        return {
            "ok": False,
            "enabled": True,
            "status": StudyStatus.NOT_AVAILABLE.value,
            "n_candidates": 0,
            "n_compositions": 0,
            "n_critical": 0,
            "records": [],
            "top_critical": [],
            "note": "No hay líneas/transformadores en servicio para N-k.",
        }

    if cfg.get("enable_n1", True):
        for c in candidates:
            records.append(evaluate_composition(bridge, [c], order=1))

    if cfg.get("enable_n2", True) and len(candidates) >= 2:
        max_n2 = int(cfg.get("max_n2", 200))
        pairs = list(itertools.combinations(candidates, 2))
        # Priorizar pares con datos de falla / primeros del ranking
        for pair in pairs[:max_n2]:
            records.append(evaluate_composition(bridge, list(pair), order=2))

    records.sort(key=lambda r: float(r.get("severity") or 0), reverse=True)
    critical = [r for r in records if int(r.get("n_violations") or 0) > 0 or not r.get("converged")]

    # Restaurar LDF base
    _quick_ldf(bridge)

    return {
        "ok": True,
        "enabled": True,
        "status": StudyStatus.SUCCESS.value,
        "n_candidates": len(candidates),
        "n_compositions": len(records),
        "n_critical": len(critical),
        "enable_n1": bool(cfg.get("enable_n1", True)),
        "enable_n2": bool(cfg.get("enable_n2", True)),
        "records": records,
        "top_critical": critical[:20],
    }


def _read_lambda_mttr(obj: Any) -> tuple[float | None, float | None]:
    lam = None
    for a in _LAMBDA_ATTRS:
        v = pf_attr(obj, a)
        if isinstance(v, (int, float)) and float(v) > 0:
            lam = float(v)
            break
        typ = safe_attr(obj, "typ_id") or safe_attr(obj, "pType")
        if typ is not None:
            v = pf_attr(typ, a)
            if isinstance(v, (int, float)) and float(v) > 0:
                lam = float(v)
                break
    mttr_h = None
    for a in _MTTR_ATTRS:
        v = pf_attr(obj, a)
        if isinstance(v, (int, float)) and float(v) > 0:
            mttr_h = float(v)
            break
        typ = safe_attr(obj, "typ_id") or safe_attr(obj, "pType")
        if typ is not None:
            v = pf_attr(typ, a)
            if isinstance(v, (int, float)) and float(v) > 0:
                mttr_h = float(v)
                break
    return lam, mttr_h


def _component_stats_with_coverage(
    bridge: PowerFactoryBridge,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Lee parametros de confiabilidad sin imputarlos y explicita su cobertura.

    La poblacion de referencia son todas las lineas y transformadores en servicio.
    Un componente solo entra al calculo si tiene *ambos* parametros, lambda y MTTR.
    Los clientes sin asignacion positiva se conservan como cero para poder marcar el
    uso posterior del reparto uniforme como un proxy, nunca como evidencia completa.
    """
    objects = [
        obj
        for obj in list(bridge.cache.lines or [])
        + list(bridge.cache.transformers or [])
        if _is_in_service(obj)
    ]
    comps: list[dict[str, Any]] = []
    missing_lambda: list[str] = []
    missing_mttr: list[str] = []
    missing_customers: list[str] = []
    for obj in objects:
        name = object_name(obj)
        lam, mttr_h = _read_lambda_mttr(obj)
        if lam is None:
            missing_lambda.append(name)
        if mttr_h is None:
            missing_mttr.append(name)
        if lam is None or mttr_h is None:
            continue
        r_years = mttr_h / _HOURS_PER_YEAR
        mu = 1.0 / r_years if r_years > 0 else 0.0
        # U = λ/(λ+μ) unavailability; A = μ/(λ+μ)
        denom = lam + mu
        u = (lam / denom) if denom > 0 else 0.0
        a = 1.0 - u
        customers_raw = pf_attr(obj, "ncustomer", "customers")
        customers = (
            float(customers_raw)
            if isinstance(customers_raw, (int, float)) and float(customers_raw) > 0
            else 0.0
        )
        if customers <= 0:
            missing_customers.append(name)
        comps.append(
            {
                "name": name,
                "lambda_per_year": lam,
                "mttr_h": mttr_h,
                "availability": a,
                "unavailability": u,
                "customers": customers,
            }
        )
    n_total = len(objects)
    n_complete = len(comps)
    n_customers = sum(c["customers"] > 0 for c in comps)
    missing_parameters = list(dict.fromkeys([*missing_lambda, *missing_mttr]))
    coverage = {
        "components_total": n_total,
        "components_with_lambda_mttr": n_complete,
        "components_missing_lambda_mttr": missing_parameters,
        "components_missing_lambda": missing_lambda,
        "components_missing_mttr": missing_mttr,
        "parameter_coverage_ratio": n_complete / n_total if n_total else 0.0,
        "components_with_customer_assignment": n_customers,
        "components_missing_customer_assignment": missing_customers,
        "customer_coverage_ratio": n_customers / n_complete if n_complete else 0.0,
        "parameter_coverage_complete": n_total > 0 and n_complete == n_total,
        "customer_assignment_complete": n_complete > 0 and n_customers == n_complete,
    }
    return comps, coverage


def _component_stats(bridge: PowerFactoryBridge) -> list[dict[str, Any]]:
    """Compatibilidad interna: devuelve solo componentes calculables."""
    return _component_stats_with_coverage(bridge)[0]


def _proxy_evidence(coverage: dict[str, Any]) -> dict[str, Any]:
    uniform = not bool(coverage.get("customer_assignment_complete"))
    return {
        "failure_parameters": "powerfactory_component_attributes",
        "customer_assignment": (
            "powerfactory_component_attributes" if not uniform else "uniform_proxy_for_missing"
        ),
        "interrupted_load_assignment": "proportional_system_load_proxy",
        "observed_outage_indices": False,
        "uses_uniform_customer_proxy": uniform,
        "uses_interrupted_load_proxy": True,
    }


def _screening_quality(
    coverage: dict[str, Any], *, records_total: int, records_valid: int
) -> dict[str, Any]:
    """Calidad conservadora: ENS/SAIFI/SAIDI proxy no son evidencia observada."""
    return {
        "complete": False,
        "records_total": records_total,
        "records_valid": records_valid,
        "records_missing": max(
            0,
            int(coverage.get("components_total", 0))
            - int(coverage.get("components_with_lambda_mttr", 0)),
        ),
        "reason": "Los indices son estimaciones proxy, no indices observados de load points.",
    }


def _simulate_component_outage_years(
    rng: np.random.Generator, lam: float, mttr_years: float, horizon_years: int
) -> list[tuple[int, float]]:
    """
    Proceso de renovación alternante up/down de un componente
    (TTF ~ Exp(lambda), TTR ~ Exp(1/MTTR); independencia entre componentes,
    Billinton & Allan — docs/bibliography.md #43) hasta `horizon_years`.

    Devuelve una lista de (año_simulado, duración_h) por cada evento de
    indisponibilidad que arranca dentro del horizonte.
    """
    events: list[tuple[int, float]] = []
    if lam <= 0:
        return events
    t = 0.0
    while t < horizon_years:
        t += rng.exponential(1.0 / lam)
        if t >= horizon_years:
            break
        down_years = rng.exponential(mttr_years) if mttr_years > 0 else 0.0
        events.append((int(t), down_years * _HOURS_PER_YEAR))
        t += down_years
    return events


def run_monte_carlo_reliability(
    bridge: PowerFactoryBridge, *, seed: int | None = None
) -> dict[str, Any]:
    """
    Evaluación de confiabilidad por simulación Monte Carlo secuencial —
    alternativa a `run_state_enumeration` para sistemas donde C(n,k) se
    vuelve intratable (n grande, k_max>2).

    Método: proceso de renovación alternante independiente por componente
    (TTF~Exp(lambda), TTR~Exp(1/MTTR)); cada evento de indisponibilidad
    interrumpe la fracción de clientes/carga del componente (mismo proxy
    que `run_state_enumeration`, sin modelo de topología/transferencia).

    Convergencia: coeficiente de variación beta = sigma/(mu·sqrt(N)) sobre
    SAIFI anual, criterio estándar de parada en la literatura de Monte
    Carlo secuencial para sistemas de potencia (beta < 5% típicamente
    aceptable). Ver docs/bibliography.md #69-72 (y #43 para el modelo base
    de disponibilidad por componente).

    Nota de trazabilidad: no fue posible acceder al texto completo de
    #69-72 (bloqueado por los editores/paywall); el criterio de
    convergencia y las definiciones de SAIFI/SAIDI/ENS se verificaron por
    fuentes abiertas equivalentes (búsqueda web) y son, además, prácticas
    estándar de la literatura de confiabilidad (IEEE 1366; Billinton &
    Allan) ya usadas en `run_state_enumeration`.
    """
    cfg = _mc_cfg()
    comps, coverage = _component_stats_with_coverage(bridge)
    if not comps:
        return {
            "ok": False,
            "enabled": True,
            "status": StudyStatus.NOT_AVAILABLE.value,
            "method": "monte_carlo",
            "n_components": 0,
            "records": [],
            "coverage": coverage,
            "metric_evidence": _proxy_evidence(coverage),
            "data_quality": _screening_quality(
                coverage, records_total=0, records_valid=0
            ),
            "validation_level": "unvalidated",
            "note": (
                "Sin λ/MTTR en líneas/TRs. Importe reliability_assets.csv "
                "o configure tasas de falla en el modelo."
            ),
            "ens_mwh": 0.0,
            "saifi": 0.0,
            "saidi_h": 0.0,
        }

    seed = seed if seed is not None else cfg.get("seed")
    rng = np.random.default_rng(seed)

    p_load = _system_load_mw(bridge)
    total_customers = sum(c["customers"] for c in comps) or 1.0
    n = len(comps)

    max_years = max(1, int(cfg.get("max_years", 2000)))
    min_years = max(1, int(cfg.get("min_years", 100)))
    check_every = max(1, int(cfg.get("check_every", 50)))
    cv_threshold = float(cfg.get("cv_threshold", 0.05))

    yearly_saifi = np.zeros(max_years)
    yearly_saidi_h = np.zeros(max_years)
    yearly_ens_mwh = np.zeros(max_years)
    n_events = 0

    for c in comps:
        lam = c["lambda_per_year"]
        mttr_years = c["mttr_h"] / _HOURS_PER_YEAR
        cust_frac = (c["customers"] / total_customers) if total_customers > 0 else (1.0 / n)
        if c["customers"] <= 0:
            cust_frac = 1.0 / n
        interrupted_mw = p_load * cust_frac
        for year, dur_h in _simulate_component_outage_years(rng, lam, mttr_years, max_years):
            yearly_saifi[year] += cust_frac
            yearly_saidi_h[year] += cust_frac * dur_h
            yearly_ens_mwh[year] += interrupted_mw * dur_h
            n_events += 1

    converged = False
    n_years_used = max_years
    cv_final = float("nan")
    for check_n in range(min(min_years, max_years), max_years + 1, check_every):
        sample = yearly_saifi[:check_n]
        mean = float(np.mean(sample))
        if mean <= 0:
            continue
        std = float(np.std(sample, ddof=1)) if check_n > 1 else 0.0
        beta = std / (mean * (check_n**0.5))
        if beta < cv_threshold:
            converged = True
            n_years_used = check_n
            cv_final = beta
            break
    else:
        sample = yearly_saifi[:max_years]
        mean = float(np.mean(sample))
        std = float(np.std(sample, ddof=1)) if max_years > 1 else 0.0
        cv_final = (std / (mean * (max_years**0.5))) if mean > 0 else float("nan")

    saifi = float(np.mean(yearly_saifi[:n_years_used]))
    saidi = float(np.mean(yearly_saidi_h[:n_years_used]))
    ens = float(np.mean(yearly_ens_mwh[:n_years_used]))

    records = [
        {
            "type": "monte_carlo_summary",
            "n_years": n_years_used,
            "saifi": saifi,
            "saidi_h": saidi,
            "ens_mwh": ens,
        }
    ]
    evidence = _proxy_evidence(coverage)
    limitations: list[str] = []
    if not coverage["parameter_coverage_complete"]:
        limitations.append("Faltan λ/MTTR en parte de los componentes en servicio.")
    if evidence["uses_uniform_customer_proxy"]:
        limitations.append("Se reparten clientes uniformemente donde no hay asignación explícita.")
    limitations.append(
        "ENS usa carga del sistema prorrateada, sin trazado topológico observado de load points."
    )
    if not converged:
        limitations.append("La simulación no alcanzó el criterio de convergencia configurado.")

    return {
        # La convergencia numérica no convierte una asignación proxy en evidencia
        # observada. Se expone por separado en `converged`.
        "ok": False,
        "enabled": True,
        "status": StudyStatus.PARTIAL.value,
        "method": "monte_carlo",
        "n_components": n,
        "n_years_simulated": n_years_used,
        "n_events": n_events,
        "converged": converged,
        "coefficient_of_variation": cv_final,
        "cv_threshold": cv_threshold,
        "system_load_mw": p_load,
        "ens_mwh": ens,
        "saifi": saifi,
        "saidi_h": saidi,
        "records": records,
        "coverage": coverage,
        "metric_evidence": evidence,
        "data_quality": _screening_quality(
            coverage, records_total=len(records), records_valid=len(records)
        ),
        "validation_level": "monte_carlo_proxy_screening",
        "limitations": limitations,
        "note": (
            f"Monte Carlo secuencial: beta={cv_final:.4f} tras {n_years_used} "
            "años simulados. Los índices son screening proxy, no observaciones "
            "ComRel/load-point. docs/bibliography.md #69-72."
        ),
    }


def run_state_enumeration(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """
    Enumeración de estados Billinton/Allan hasta orden k_max.

    ENS ≈ Σ P_state × P_load × T (T=8760 h) para estados con ≥1 falla.
    SAIDI/SAIFI aproximados con clientes del componente fallado (si hay).
    """
    cfg = _state_cfg()
    if not cfg.get("enabled", True):
        return {
            "ok": False,
            "enabled": False,
            "status": StudyStatus.NOT_APPLICABLE.value,
            "records": [],
            "note": "state_enumeration disabled",
        }

    comps, coverage = _component_stats_with_coverage(bridge)
    if not comps:
        return {
            "ok": False,
            "enabled": True,
            "status": StudyStatus.NOT_AVAILABLE.value,
            "n_components": 0,
            "records": [],
            "coverage": coverage,
            "metric_evidence": _proxy_evidence(coverage),
            "data_quality": _screening_quality(
                coverage, records_total=0, records_valid=0
            ),
            "validation_level": "unvalidated",
            "note": (
                "Sin λ/MTTR en líneas/TRs. Importe reliability_assets.csv "
                "o configure tasas de falla en el modelo."
            ),
            "ens_mwh": 0.0,
            "saifi": 0.0,
            "saidi_h": 0.0,
        }

    k_max = max(1, int(cfg.get("k_max", 2)))
    min_p = float(cfg.get("min_state_prob", 1.0e-8))
    p_load = _system_load_mw(bridge)
    total_customers = sum(c["customers"] for c in comps) or 1.0

    # Probabilidad del estado sano
    p_up = 1.0
    for c in comps:
        p_up *= c["availability"]

    records: list[dict[str, Any]] = [
        {
            "type": "state",
            "order": 0,
            "failed": [],
            "probability": p_up,
            "ens_mwh": 0.0,
            "saifi_contrib": 0.0,
            "saidi_contrib_h": 0.0,
        }
    ]

    ens = 0.0
    saifi = 0.0
    saidi = 0.0
    n = len(comps)

    for k in range(1, min(k_max, n) + 1):
        for idxs in itertools.combinations(range(n), k):
            failed = [comps[i] for i in idxs]
            # P ≈ Π U_i × Π A_j (j not failed) — aproximación independiente
            p = 1.0
            for i, c in enumerate(comps):
                p *= c["unavailability"] if i in idxs else c["availability"]
            if p < min_p:
                continue
            # Carga interrumpida: fracción por # fallas (proxy) o clientes
            cust = sum(c["customers"] for c in failed) or (total_customers * k / max(n, 1))
            frac = min(1.0, cust / total_customers) if total_customers > 0 else (k / max(n, 1))
            interrupted_mw = p_load * frac
            # Duración media del estado ≈ max MTTR de fallados (h)
            dur_h = max(c["mttr_h"] for c in failed)
            ens_state = p * interrupted_mw * _HOURS_PER_YEAR
            saifi_c = p * (cust / total_customers)
            saidi_c = p * dur_h * (cust / total_customers)
            ens += ens_state
            saifi += saifi_c
            saidi += saidi_c
            records.append(
                {
                    "type": "state",
                    "order": k,
                    "failed": [c["name"] for c in failed],
                    "probability": p,
                    "ens_mwh": ens_state,
                    "saifi_contrib": saifi_c,
                    "saidi_contrib_h": saidi_c,
                    "interrupted_mw": interrupted_mw,
                    "duration_h": dur_h,
                }
            )

    records.sort(key=lambda r: float(r.get("probability") or 0), reverse=True)
    evidence = _proxy_evidence(coverage)
    limitations: list[str] = []
    if not coverage["parameter_coverage_complete"]:
        limitations.append("Faltan λ/MTTR en parte de los componentes en servicio.")
    if evidence["uses_uniform_customer_proxy"]:
        limitations.append("Se reparten clientes uniformemente donde no hay asignación explícita.")
    limitations.append(
        "ENS usa carga del sistema prorrateada, sin trazado topológico observado de load points."
    )

    visible_records = records[:500]
    return {
        "ok": False,
        "enabled": True,
        "status": StudyStatus.PARTIAL.value,
        "n_components": n,
        "k_max": k_max,
        "p_system_up": p_up,
        "system_load_mw": p_load,
        "ens_mwh": ens,
        "saifi": saifi,
        "saidi_h": saidi,
        "n_states": len(records),
        "records": visible_records,
        "coverage": coverage,
        "metric_evidence": evidence,
        "data_quality": _screening_quality(
            coverage,
            records_total=len(records),
            records_valid=len(visible_records),
        ),
        "validation_level": "analytical_state_enumeration_proxy_screening",
        "limitations": limitations,
        "note": (
            "Enumeración analítica Billinton/Allan. Los índices son screening "
            "proxy y no sustituyen resultados observados de ComRel/load points."
        ),
    }


def run_all(bridge: PowerFactoryBridge) -> dict[str, Any]:
    """Ejecuta composiciones N-k + enumeración de estados (+ Monte Carlo si está habilitado)."""
    compositions = run_contingency_compositions(bridge)
    states = run_state_enumeration(bridge)
    result: dict[str, Any] = {
        "compositions": compositions,
        "state_enumeration": states,
    }
    if _mc_cfg().get("enabled", False):
        result["monte_carlo"] = run_monte_carlo_reliability(bridge)
    return result
