"""Generador determinista de escenarios compartidos por todas las tecnologías."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping

from .contracts import Scenario


def generate_scenarios(
    *,
    years: Iterable[int],
    source: str,
    source_checksum: str,
    failed_components: Iterable[str] = (),
    seasons: Iterable[str] = ("representative",),
    assumptions: Mapping[str, Any] | None = None,
) -> tuple[Scenario, ...]:
    if not source or not source_checksum:
        raise ValueError("source y source_checksum son obligatorios")
    common = dict(assumptions or {})
    definitions: list[dict[str, Any]] = []
    for year in years:
        for demand in ("maximum", "average", "minimum"):
            for growth in ("high", "medium", "low"):
                for dg in ("minimum", "maximum"):
                    for season in seasons:
                        definitions.append(
                            {
                                "year": year,
                                "demand_level": demand,
                                "growth_sensitivity": growth,
                                "distributed_generation": dg,
                                "season": season,
                                "operating_state": "normal",
                                "failed_component": None,
                            }
                        )
        for component in failed_components:
            definitions.append(
                {
                    "year": year,
                    "demand_level": "maximum",
                    "growth_sensitivity": "medium",
                    "distributed_generation": "minimum",
                    "season": "representative",
                    "operating_state": "contingency_n1",
                    "failed_component": component,
                }
            )
    probability = 1 / len(definitions) if definitions else 0.0
    result = []
    for index, definition in enumerate(definitions, start=1):
        serialized = json.dumps(
            {**definition, "source_checksum": source_checksum, "assumptions": common},
            sort_keys=True,
            default=str,
        )
        checksum = hashlib.sha256(serialized.encode()).hexdigest()
        result.append(
            Scenario(
                identifier=f"SC-{index:05d}",
                probability=probability,
                source=source,
                checksum=checksum,
                assumptions=common,
                coverage=1.0,
                quality="high",
                **definition,
            )
        )
    return tuple(result)
