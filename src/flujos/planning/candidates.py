"""Generación y depuración común de posiciones candidatas."""

from __future__ import annotations

from typing import Any, Iterable, Mapping


def unique_installable(
    rows: Iterable[Mapping[str, Any]], *, required: tuple[str, ...]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accepted, rejected, seen = [], [], set()
    for row in rows:
        item = dict(row)
        identity = (item.get("bus"), item.get("element"), item.get("from_bus"), item.get("to_bus"))
        missing = [key for key in required if item.get(key) is None]
        reasons = []
        if identity in seen:
            reasons.append("duplicate_location")
        if item.get("in_service") is not True:
            reasons.append("out_of_service")
        if item.get("installation_allowed") is not True:
            reasons.append("installation_restricted")
        if missing:
            reasons.append("missing_technical_data")
        if reasons:
            rejected.append({**item, "reasons": reasons, "missing": missing})
        else:
            accepted.append(item)
            seen.add(identity)
    return accepted, rejected
