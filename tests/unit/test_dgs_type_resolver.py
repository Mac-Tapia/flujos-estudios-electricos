from __future__ import annotations

from flujos.ingestion.dgs_type_resolver import complete_empty_dgs_line_types, resolve_dgs_line_types
from flujos.ingestion.manufacturer_catalog import (
    CableCatalogEntry,
    detect_cable_attributes,
    match_catalog_entry,
)


def _entry() -> CableCatalogEntry:
    return CableCatalogEntry(
        "P-150",
        "Prysmian",
        "Cable AL 4x150",
        0.6,
        150,
        "al",
        4,
        "underground",
        0.2,
        0.08,
        0.25,
        "https://australia.prysmian.com/catalog.pdf",
        "2026-01-01",
        "a" * 64,
    )


def test_example2_foreign_key_resolves_against_external_library() -> None:
    tables = {"ElmLne": [{"FID": "L1", "loc_name": "Line", "typ_id": "TYPE-1"}]}
    result = resolve_dgs_line_types(
        tables, external_type_library=[{"FID": "TYPE-1", "loc_name": "Cable"}]
    )
    assert result["status"] == "complete"
    assert result["resolved"][0]["type_resolution"]["method"] == "dgs_foreign_key"
    assert result["resolved"][0]["type_resolution"]["inferred"] is False


def test_catalog_requires_all_exact_attributes() -> None:
    attributes = detect_cable_attributes("Prysmian cable AL 4x150")
    attributes["voltage_kv"] = 0.6
    assert match_catalog_entry(attributes, [_entry()])["status"] == "matched"
    incomplete = detect_cable_attributes("LN_0056")
    incomplete["voltage_kv"] = 0.4
    assert match_catalog_entry(incomplete, [_entry()])["status"] == "unresolved"


def test_no_default_is_invented_for_ambiguous_line() -> None:
    result = resolve_dgs_line_types(
        {"ElmLne": [{"FID": "1", "loc_name": "LN_0056", "voltage_kv": 0.4}]},
        manufacturer_catalog=[_entry()],
    )
    assert result["status"] == "incomplete"
    assert result["counts"]["unresolved"] == 1
    assert result["automatic_defaults_used"] is False


def test_completion_changes_only_empty_type_ids() -> None:
    tables = {
        "TypLne": [{"FID": "T1", "loc_name": "Default"}, {"FID": "T2", "loc_name": "Existing"}],
        "ElmTerm": [{"FID": "B1", "uknom": "0,4"}, {"FID": "B2", "uknom": "0,4"}],
        "StaCubic": [{"obj_id": "L1", "fold_id": "B1"}, {"obj_id": "L1", "fold_id": "B2"}],
        "ElmLne": [{"FID": "L1", "typ_id": None}, {"FID": "L2", "typ_id": "T2"}],
    }
    result = complete_empty_dgs_line_types(
        tables, defaults_by_voltage={"0.4": "Default"}, unknown_voltage_default="Default"
    )
    assert tables["ElmLne"][0]["typ_id"] == "T1"
    assert tables["ElmLne"][1]["typ_id"] == "T2"
    assert result["counts"] == {"completed": 1, "preserved": 1, "unresolved": 0}
    assert result["overwritten_existing_values"] == 0
