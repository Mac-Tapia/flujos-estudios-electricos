"""Gate eléctrico común y detector explícito de regresiones críticas."""

from __future__ import annotations

from typing import Any, Mapping

CHECKS = (
    "power_flow",
    "time_series_voltage",
    "thermal_capacity",
    "short_circuit",
    "protection_coordination",
    "n1_contingency",
    "reliability",
    "losses",
    "quality_continuity",
)
LOWER_IS_BETTER = (
    "voltage_violations",
    "overloaded_assets",
    "saifi",
    "saidi_h",
    "ens_mwh",
    "losses_mwh",
)


def technical_gate(
    *,
    base: Mapping[str, Any],
    alternative: Mapping[str, Any],
    required_checks: tuple[str, ...] = CHECKS,
) -> dict[str, Any]:
    missing = [name for name in required_checks if alternative.get(name) is None]
    failed = [name for name in required_checks if alternative.get(name) is False]
    regressions = [
        name
        for name in LOWER_IS_BETTER
        if isinstance(base.get(name), (int, float))
        and isinstance(alternative.get(name), (int, float))
        and alternative[name] > base[name]
    ]
    eligible = not missing and not failed and not regressions
    return {
        "status": "eligible_for_technical_review" if eligible else "infeasible",
        "technical_validation_complete": eligible,
        "requires_human_review": True,
        "missing_checks": missing,
        "failed_checks": failed,
        "critical_regressions": regressions,
    }
