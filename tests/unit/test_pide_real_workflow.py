"""Datos reales, ejecución PowerFactory simulada y revisión profesional."""

from __future__ import annotations

import csv
from pathlib import Path
from types import SimpleNamespace

import pytest

from flujos.pide.powerfactory import execute_pide_powerfactory, select_powerfactory_scenarios
from flujos.pide.real_conversion import build_study_input_from_real_data
from flujos.pide.real_data import SCHEMAS, load_and_validate_real_data, write_csv_templates
from flujos.pide.review import create_review_package, record_professional_review


def _write_rows(root: Path, name: str, rows: list[dict[str, object]]) -> None:
    fields = [field.name for field in SCHEMAS[name]]
    with (root / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _valid_data(root: Path) -> None:
    write_csv_templates(root)
    _write_rows(
        root,
        "metadata",
        [
            {
                "company": "EDE",
                "base_year": 2026,
                "responsible": "Ing.",
                "currency": "USD",
                "cost_base_year": 2026,
                "discount_rate": 0.12,
                "source": "Directorio",
            }
        ],
    )
    _write_rows(
        root,
        "systems",
        [
            {
                "system_code": "S1",
                "system_name": "Sistema",
                "sector": "2",
                "concession_area": "Área",
                "zrt": "ZRT",
                "system_type": "grounded_wye",
                "topology": "radial",
                "mt_nominal_kv": 22.9,
                "source": "PF",
            }
        ],
    )
    market = []
    for year in range(2017, 2027):
        market.append(
            {
                "year": year,
                "system_code": "S1",
                "voltage_level": "MT",
                "consumption_sector": "residential",
                "market_type": "regulated",
                "energy_mwh": 1000,
                "maximum_demand_mw": 1,
                "load_factor": 0.5,
                "losses_mwh": 10,
                "source": "Comercial",
            }
        )
    _write_rows(root, "market_history", market)
    _write_rows(
        root,
        "demand_drivers",
        [
            {
                "driver_id": "D1",
                "system_code": "S1",
                "driver_type": "socioeconomic",
                "year": 2026,
                "variable": "population",
                "value": 1000,
                "unit": "persons",
                "source": "INEI",
            }
        ],
    )
    _write_rows(
        root,
        "losses",
        [
            {
                "year": 2026,
                "system_code": "S1",
                "voltage_level": "MT",
                "loss_type": "technical",
                "energy_mwh": 10,
                "power_mw": 0.1,
                "vad_recognized_pct": 0.05,
                "source": "VAD",
            }
        ],
    )
    _write_rows(
        root,
        "load_points",
        [
            {
                "code": "L1",
                "system_code": "S1",
                "easting_m": 500000,
                "northing_m": 9500000,
                "utm_zone": 18,
                "hemisphere": "S",
                "demand_mw": 1,
                "concentrated": False,
                "is_public_lighting": False,
                "source": "GIS",
            }
        ],
    )
    _write_rows(
        root,
        "assets",
        [
            {
                "element": "LINE1",
                "pf_class": "ElmLne",
                "system_code": "S1",
                "inventory_class": "mt_overhead_network",
                "owner": "EDE",
                "quantity": 1,
                "length_km": 2,
                "capacity_kva": 0,
                "age_years": 5,
                "condition": "good",
                "standardized": True,
                "safety_status": "safe",
                "technology": "AAAC",
                "source": "GIS",
            }
        ],
    )
    _write_rows(
        root,
        "network_topology",
        [
            {
                "element": "LINE1",
                "pf_class": "ElmLne",
                "system_code": "S1",
                "from_bus": "B1",
                "to_bus": "B2",
                "normally_closed": True,
                "phases": "ABC",
                "nominal_kv": 22.9,
                "rated_current_a": 200,
                "source": "PF",
            }
        ],
    )
    _write_rows(
        root,
        "protection_switching",
        [
            {
                "element": "LINE1",
                "pf_class": "ElmLne",
                "system_code": "S1",
                "upstream_device": "R1",
                "downstream_device": "F1",
                "curve": "IEC NI",
                "pickup_a": 100,
                "time_dial": 0.2,
                "interrupting_capacity_ka": 16,
                "switching_time_min": 1,
                "source": "Protection study",
            }
        ],
    )
    _write_rows(
        root,
        "reliability",
        [
            {
                "element": "LINE1",
                "system_code": "S1",
                "failure_rate_per_year": 0.1,
                "mttr_hours": 4,
                "customers": 100,
                "annual_interruptions": 10,
                "annual_interruption_hours": 20,
                "source": "Interruptions",
            }
        ],
    )
    _write_rows(
        root,
        "scenarios",
        [
            {
                "scenario_id": "BASE",
                "pf_study_case": "SC-BASE",
                "horizon_year": 0,
                "operating_state": "normal",
                "probability": 1,
                "demand_multiplier": 1,
                "generation_multiplier": 1,
                "source": "PF",
            }
        ],
    )
    _write_rows(
        root,
        "project_costs",
        [
            {
                "project_code": "P1",
                "cost_nature": "materials",
                "cost_component": "proteccion_seccionamiento",
                "cost_item": "Reconectador",
                "quantity": 1,
                "unit": "und",
                "unit_cost": 100,
                "currency": "USD",
                "price_base_year": 2026,
                "includes_igv": False,
                "source_date": "2026-01-01",
                "source": "Quote",
            }
        ],
    )
    _write_rows(
        root,
        "projects",
        [
            {
                "code": "P1",
                "name": "Proyecto",
                "system_code": "S1",
                "rubric": "mejoramiento",
                "horizon_year": 4,
                "department": "Loreto",
                "province": "Maynas",
                "district": "Iquitos",
                "objective": "Calidad",
                "scope": "Instalar",
                "users": 100,
                "demand_kw": 1000,
                "energy_kwh": 1000000,
                "easting_m": 500000,
                "northing_m": 9500000,
                "utm_zone": 18,
                "hemisphere": "S",
                "map_scale": "1:10000",
                "technical_evidence_file": "technical.json",
                "current_demand_vad_recognized": False,
                "source": "Study",
            }
        ],
    )
    _write_rows(
        root,
        "project_economics",
        [
            {
                "project_code": "P1",
                "annual_om": 1,
                "annual_loss_cost": 1,
                "annual_quality_cost": 1,
                "annual_benefit": 20,
                "life_years": 30,
                "source": "Study",
            }
        ],
    )
    _write_rows(
        root,
        "budgets",
        [
            {"horizon_year": year, "amount": 1000, "currency": "USD", "source": "Budget"}
            for year in (4, 5, 6, 7)
        ],
    )
    (root / "technical.json").write_text(
        '{"technically_feasible": true, "priority_criteria": {"quality": 1}}', encoding="utf-8"
    )
    (root / "economic.json").write_text('{"feasible": true}', encoding="utf-8")
    _write_rows(
        root,
        "review",
        [
            {
                "reviewer_name": "Ingeniero",
                "professional_license": "CIP-1",
                "specialty": "Electricidad",
                "organization": "EDE",
                "decision": "approved",
                "observations": "",
                "review_date": "2026-08-20",
                "signature_file": "review.p7s",
            }
        ],
    )
    _write_rows(
        root,
        "long_term_alternatives",
        [
            {
                "code": f"A{year}",
                "name": f"Alternativa {year}",
                "system_code": "S1",
                "rubric": "ampliacion_y_reforzamiento",
                "horizon_year": year,
                "users": 100,
                "demand_kw": 1000,
                "energy_kwh": 1000000,
                "mt_network_km": 1,
                "sed_kva": 0,
                "bt_network_km": 0,
                "technical_evidence_file": "technical.json",
                "economic_evidence_file": "economic.json",
                "user_benefits": "new demand",
                "source": "Study",
            }
            for year in (4, 8, 12, 16, 20)
        ],
    )
    _write_rows(
        root,
        "project_technical",
        [
            {
                "project_code": "P1",
                "technology": "recloser",
                "parameter": "rated_current",
                "value": "200",
                "unit": "A",
                "source": "Datasheet",
            }
        ],
    )
    _write_rows(
        root,
        "project_schedule",
        [
            {
                "project_code": "P1",
                "activity": "Installation",
                "start_month": 1,
                "end_month": 2,
                "responsible": "EDE",
                "predecessor": "",
            }
        ],
    )


def test_real_data_package_validates_and_detects_cross_reference(tmp_path: Path) -> None:
    _valid_data(tmp_path)
    valid = load_and_validate_real_data(tmp_path)
    assert valid["status"] == "complete"
    assert all(valid["checksums"].values())
    _write_rows(
        tmp_path,
        "reliability",
        [
            {
                "element": "UNKNOWN",
                "system_code": "S1",
                "failure_rate_per_year": 1,
                "mttr_hours": 1,
                "customers": 1,
                "annual_interruptions": 1,
                "annual_interruption_hours": 1,
                "source": "x",
            }
        ],
    )
    invalid = load_and_validate_real_data(tmp_path)
    assert any(error.get("error") == "unknown_asset" for error in invalid["errors"])


class _FakeBridge:
    def __init__(self) -> None:
        self.scenario = SimpleNamespace(key="SC-BASE", name="Base")

    def list_scenarios(self):
        return [self.scenario]

    def run_all_studies_all_scenarios(self, study_types, scenarios):
        return {"scenarios": {"SC-BASE": {study: {"status": "success"} for study in study_types}}}


def test_powerfactory_runner_requires_exact_declared_cases(tmp_path: Path) -> None:
    bridge = _FakeBridge()
    selected, errors = select_powerfactory_scenarios(bridge, [{"pf_study_case": "missing"}])
    assert not selected and errors
    result = execute_pide_powerfactory(
        bridge,
        scenario_rows=[{"pf_study_case": "SC-BASE"}],
        input_checksums={"x": "abc"},
        output_path=tmp_path / "pf.json",
        study_types=("load_flow",),
    )
    assert result["complete"]
    assert result["result_sha256"]


def test_real_package_converts_without_imputing_evidence(tmp_path: Path) -> None:
    _valid_data(tmp_path)
    validated = load_and_validate_real_data(tmp_path)
    pf = execute_pide_powerfactory(
        _FakeBridge(),
        scenario_rows=validated["data"]["scenarios"],
        input_checksums=validated["checksums"],
        output_path=tmp_path / "pf.json",
    )
    study_input = build_study_input_from_real_data(
        validated, data_dir=tmp_path, powerfactory_result=pf
    )
    assert study_input.validate()["complete"]
    assert study_input.projects[0].economic_inputs["life_years"] == 30
    assert study_input.projects[0].technical_evaluation["sha256"]


def test_review_hashes_files_and_rejects_changed_evidence(tmp_path: Path) -> None:
    evidence = tmp_path / "result.json"
    evidence.write_text("{}", encoding="utf-8")
    manifest_path = tmp_path / "manifest.json"
    package = create_review_package([evidence], manifest_path)
    assert package["status"] == "ready_for_review"
    signature = tmp_path / "signature.p7s"
    signature.write_bytes(b"external-signature")
    review = record_professional_review(
        manifest_path,
        reviewer_name="Ing. Uno",
        professional_license="CIP-1",
        specialty="Electricidad",
        organization="EDE",
        decision="approved",
        observations="",
        signature_file=signature,
        output_path=tmp_path / "review.json",
    )
    assert review["status"] == "signed_external_evidence_attached"
    assert review["signature_identity_cryptographically_verified"] is False
    evidence.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="cambió"):
        record_professional_review(
            manifest_path,
            reviewer_name="Ing. Uno",
            professional_license="CIP-1",
            specialty="Electricidad",
            organization="EDE",
            decision="approved",
            observations="",
            signature_file=signature,
            output_path=tmp_path / "review2.json",
        )
