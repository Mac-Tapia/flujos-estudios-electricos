"""Diagnóstico PIDE y evaluación técnica conservadora de alternativas."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping

from .contracts import evidence_gate

INVENTORY_CLASSES = (
    "mt_overhead_network",
    "mt_underground_network",
    "protection_switching",
    "poles",
    "distribution_substations",
    "bt_sp_network",
    "bt_ap_network",
    "public_lighting_equipment",
)


def summarize_inventory(assets: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    rows = list(assets)
    totals: dict[str, dict[str, float]] = defaultdict(
        lambda: {"quantity": 0.0, "length_km": 0.0, "capacity_kva": 0.0}
    )
    missing: list[str] = []
    state_counts: Counter[str] = Counter()
    for index, asset in enumerate(rows):
        cls = str(asset.get("inventory_class") or "")
        if cls not in INVENTORY_CLASSES:
            missing.append(f"asset[{index}].inventory_class")
            continue
        if not asset.get("system_code") or not asset.get("source"):
            missing.append(f"asset[{index}].identity_or_source")
        for field in ("quantity", "length_km", "capacity_kva"):
            value = asset.get(field, 0.0)
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(value)
                or value < 0
            ):
                missing.append(f"asset[{index}].{field}")
            else:
                totals[cls][field] += float(value)
        for field in ("age_years", "condition", "standardized", "safety_status", "owner"):
            if asset.get(field) in (None, ""):
                missing.append(f"asset[{index}].{field}")
        state_counts[str(asset.get("condition") or "unknown")] += 1
    return {
        "status": "complete" if rows and not missing else "incomplete",
        "records": rows,
        "totals": dict(totals),
        "condition_counts": dict(state_counts),
        "missing_fields": sorted(set(missing)),
    }


def diagnose_systems(study_results: Mapping[str, Any]) -> dict[str, Any]:
    """Consolida evidencia normal/contingencia sin fabricar cumplimiento."""
    required = {
        "normal_load_flow": study_results.get("load_flow"),
        "contingency_analysis": study_results.get("contingency_analysis"),
        "mt_voltage": study_results.get("mt_voltage"),
        "bt_voltage": study_results.get("bt_voltage"),
        "active_reactive_profiles": study_results.get("active_reactive_profiles"),
        "technical_losses": study_results.get("technical_losses"),
        "nontechnical_losses": study_results.get("nontechnical_losses"),
        "reliability": study_results.get("reliability"),
        "protection_coordination": study_results.get("protection_coordination"),
        "load_transfer": study_results.get("load_transfer"),
        "asset_condition": study_results.get("asset_condition"),
    }
    gate = evidence_gate(required)
    issues: list[dict[str, Any]] = []
    for study, payload in required.items():
        if not isinstance(payload, Mapping):
            continue
        for violation in payload.get("violations") or []:
            issues.append({"study": study, "violation": violation})
        status = str(payload.get("status") or "")
        if status and status != "success":
            issues.append({"study": study, "violation": f"study_status:{status}"})
    return {
        "status": gate["status"],
        "evidence": gate,
        "issues": issues,
        "base_case_defined": bool(required["normal_load_flow"]),
        "conditions": ("normal", "contingency"),
        "source_results": dict(study_results),
    }


def evaluate_alternative_technical(
    *,
    base: Mapping[str, Any],
    alternative: Mapping[str, Any],
    maximum_allowed_loading_pct: float = 100.0,
    maximum_allowed_voltage_drop_pct: float | None = None,
) -> dict[str, Any]:
    """Gate de caída de tensión, confiabilidad y cargabilidad (art. 13)."""
    required_metrics = (
        ("maximum_voltage_drop_pct", "lower"),
        ("voltage_violations", "lower"),
        ("maximum_loading_pct", "lower"),
        ("overloaded_assets", "lower"),
        ("saifi", "lower"),
        ("saidi_h", "lower"),
    )
    missing: list[str] = []
    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    for metric, _direction in required_metrics:
        before, after = base.get(metric), alternative.get(metric)
        if not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
            missing.append(metric)
            continue
        delta = float(after) - float(before)
        record = {
            "metric": metric,
            "base": float(before),
            "alternative": float(after),
            "delta": delta,
        }
        if delta > 1e-9:
            regressions.append(record)
        elif delta < -1e-9:
            improvements.append(record)
    required_checks = {
        "normal_case_converged": alternative.get("normal_case_converged") is True,
        "contingency_case_converged": alternative.get("contingency_case_converged") is True,
        "voltage_compliant": alternative.get("voltage_compliant") is True,
        "thermal_compliant": alternative.get("thermal_compliant") is True,
        "protection_compliant": alternative.get("protection_compliant") is True,
        "safety_compliant": alternative.get("safety_compliant") is True,
    }
    failed_checks = sorted(name for name, value in required_checks.items() if not value)
    loading = alternative.get("maximum_loading_pct")
    if isinstance(loading, (int, float)) and float(loading) > maximum_allowed_loading_pct:
        failed_checks.append("maximum_loading_limit")
    voltage_drop = alternative.get("maximum_voltage_drop_pct")
    if (
        maximum_allowed_voltage_drop_pct is not None
        and isinstance(voltage_drop, (int, float))
        and float(voltage_drop) > maximum_allowed_voltage_drop_pct
    ):
        failed_checks.append("maximum_voltage_drop_limit")
    failed_checks = sorted(set(failed_checks))
    if missing:
        status, feasible = "incomplete", False
    elif failed_checks or regressions:
        status, feasible = "infeasible", False
    else:
        status, feasible = "feasible", True
    return {
        "status": status,
        "technically_feasible": feasible,
        "missing_metrics": sorted(missing),
        "failed_checks": failed_checks,
        "regressions": regressions,
        "improvements": improvements,
        "checks": required_checks,
        "limits": {
            "maximum_allowed_loading_pct": maximum_allowed_loading_pct,
            "maximum_allowed_voltage_drop_pct": maximum_allowed_voltage_drop_pct,
        },
        "source_adapter": "compatible_mapping_red_universal",
    }
