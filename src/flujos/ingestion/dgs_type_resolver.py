"""Resolución Example1/Example2 y enriquecimiento inequívoco de líneas DGS."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable, Mapping

from .manufacturer_catalog import CableCatalogEntry, detect_cable_attributes, match_catalog_entry


def complete_empty_dgs_line_types(
    tables: Mapping[str, list[dict[str, Any]]],
    *,
    defaults_by_voltage: Mapping[str, str],
    unknown_voltage_default: str | None = None,
) -> dict[str, Any]:
    """Completa exclusivamente ``typ_id`` vacíos; jamás sobrescribe uno existente."""
    types = list(tables.get("TypLne") or [])
    type_by_name = {str(row.get("loc_name") or ""): row for row in types}
    type_by_id = {str(row.get("FID") or ""): row for row in types}
    requested = set(defaults_by_voltage.values()) | (
        {unknown_voltage_default} if unknown_voltage_default else set()
    )
    missing_defaults = sorted(
        name for name in requested if name not in type_by_name and name not in type_by_id
    )
    if missing_defaults:
        raise ValueError(f"Los tipos predeterminados no existen en TypLne: {missing_defaults}")
    terms = {str(row.get("FID")): row for row in tables.get("ElmTerm") or []}
    endpoints: dict[str, list[str]] = defaultdict(list)
    for cubic in tables.get("StaCubic") or []:
        if cubic.get("obj_id") and cubic.get("fold_id"):
            endpoints[str(cubic["obj_id"])].append(str(cubic["fold_id"]))
    completed, preserved = [], []
    for line in tables.get("ElmLne") or []:
        if line.get("typ_id") not in (None, ""):
            preserved.append({"line": line.get("FID"), "typ_id": line["typ_id"], "changed": False})
            continue
        voltages = {
            f"{float(str(terms[terminal].get('uknom')).replace(',', '.')):g}"
            for terminal in endpoints.get(str(line.get("FID")), [])
            if terminal in terms and terms[terminal].get("uknom") is not None
        }
        voltage = next(iter(voltages)) if len(voltages) == 1 else None
        requested_type = (
            defaults_by_voltage.get(str(voltage))
            if voltage is not None
            else unknown_voltage_default
        )
        if not requested_type:
            completed.append(
                {
                    "line": line.get("FID"),
                    "changed": False,
                    "status": "unresolved",
                    "voltage_kv": voltage,
                }
            )
            continue
        type_row = type_by_name.get(requested_type) or type_by_id[requested_type]
        line["typ_id"] = type_row["FID"]
        line["typ_id_inferred"] = True
        line["typ_id_inference_method"] = (
            "configured_voltage_default"
            if voltage is not None
            else "configured_unknown_voltage_default"
        )
        line["typ_id_inference_confidence"] = "low"
        line["typ_id_originally_empty"] = True
        completed.append(
            {
                "line": line.get("FID"),
                "typ_id": line["typ_id"],
                "type_name": type_row.get("loc_name"),
                "changed": True,
                "voltage_kv": voltage,
                "confidence": "low",
            }
        )
    unresolved = [row for row in completed if not row.get("changed")]
    return {
        "status": "complete" if not unresolved else "incomplete",
        "completed": [row for row in completed if row.get("changed")],
        "preserved": preserved,
        "unresolved": unresolved,
        "counts": {
            "completed": sum(bool(row.get("changed")) for row in completed),
            "preserved": len(preserved),
            "unresolved": len(unresolved),
        },
        "rule": "fill_empty_only",
        "overwritten_existing_values": 0,
    }


def resolve_dgs_line_types(
    tables: Mapping[str, list[dict[str, Any]]],
    *,
    external_type_library: Iterable[Mapping[str, Any]] = (),
    manufacturer_catalog: Iterable[CableCatalogEntry] = (),
) -> dict[str, Any]:
    local_types = list(tables.get("TypLne") or [])
    all_types = [*local_types, *(dict(row) for row in external_type_library)]
    by_key: dict[str, dict[str, Any]] = {}
    for row in all_types:
        for key in (
            row.get("FID"),
            row.get("for_name"),
            row.get("loc_name"),
            row.get("catalog_code"),
        ):
            if key:
                by_key[str(key)] = dict(row)
    sections_by_line: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for section in tables.get("ElmLnesec") or []:
        sections_by_line[str(section.get("fold_id") or "")].append(section)
    resolved, unresolved = [], []
    for source in tables.get("ElmLne") or []:
        line = dict(source)
        identifier = str(line.get("FID") or line.get("loc_name") or "")
        type_key = str(line.get("typ_id") or "")
        sections = sections_by_line.get(identifier, [])
        section_keys = sorted({str(row.get("typ_id")) for row in sections if row.get("typ_id")})
        candidate_keys = [key for key in (type_key, *section_keys) if key]
        matches = {key: by_key[key] for key in candidate_keys if key in by_key}
        if len(matches) == 1:
            key, type_row = next(iter(matches.items()))
            was_inferred = line.get("typ_id_inferred") is True
            resolved.append(
                {
                    **line,
                    "resolved_type": type_row,
                    "type_resolution": {
                        "status": "resolved",
                        "method": line.get("typ_id_inference_method")
                        if was_inferred
                        else "dgs_foreign_key",
                        "key": key,
                        "confidence": line.get("typ_id_inference_confidence")
                        if was_inferred
                        else "exact",
                        "inferred": was_inferred,
                    },
                }
            )
            continue
        attributes = detect_cable_attributes(
            line.get("loc_name"), *(row.get("loc_name") for row in sections)
        )
        if line.get("voltage_kv") is not None:
            attributes["voltage_kv"] = line["voltage_kv"]
        catalog_match = match_catalog_entry(attributes, manufacturer_catalog)
        if catalog_match["status"] == "matched":
            resolved.append(
                {
                    **line,
                    "resolved_type": catalog_match["entry"],
                    "type_resolution": {
                        "status": "resolved",
                        "method": "official_manufacturer_catalog_exact_attributes",
                        "confidence": "exact",
                        "inferred": True,
                        "source_url": catalog_match["entry"]["source_url"],
                        "source_sha256": catalog_match["entry"]["source_sha256"],
                    },
                }
            )
        else:
            unresolved.append(
                {
                    **line,
                    "type_resolution": {
                        "status": catalog_match["status"],
                        "method": "none",
                        "attributes": attributes,
                        "missing": catalog_match.get("missing") or [],
                        "candidate_count": len(catalog_match.get("matches") or []),
                    },
                }
            )
    return {
        "status": "complete" if not unresolved else "incomplete",
        "resolved": resolved,
        "unresolved": unresolved,
        "counts": {
            "lines": len(resolved) + len(unresolved),
            "resolved": len(resolved),
            "unresolved": len(unresolved),
        },
        "rules": [
            "DGS typ_id/FID or foreign key",
            "section typ_id",
            "official catalog exact voltage+section+material+cores+installation",
        ],
        "automatic_defaults_used": False,
    }
