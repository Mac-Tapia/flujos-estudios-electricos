"""Resultados interoperables de candidatos y cartera."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping


def write_geojson(rows: Iterable[Mapping[str, Any]], path: str | Path) -> Path:
    features = []
    for row in rows:
        if row.get("longitude") is None or row.get("latitude") is None:
            continue
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [row["longitude"], row["latitude"]]},
                "properties": {
                    key: value for key, value in row.items() if key not in {"longitude", "latitude"}
                },
            }
        )
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            {"type": "FeatureCollection", "features": features},
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    return target
