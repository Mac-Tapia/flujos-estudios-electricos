"""Formatos de carga y validación cruzada para datos PIDE reales."""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from flujos.contracts import file_sha256


@dataclass(frozen=True)
class FieldSpec:
    name: str
    kind: str = "text"
    required: bool = True
    allowed: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    unit: str | None = None


SCHEMAS: dict[str, tuple[FieldSpec, ...]] = {
    "metadata": (
        FieldSpec("company"),
        FieldSpec("base_year", "integer"),
        FieldSpec("responsible"),
        FieldSpec("currency"),
        FieldSpec("cost_base_year", "integer"),
        FieldSpec("discount_rate", "number", minimum=0, maximum=1),
        FieldSpec("source"),
    ),
    "systems": (
        FieldSpec("system_code"),
        FieldSpec("system_name"),
        FieldSpec("sector"),
        FieldSpec("concession_area"),
        FieldSpec("zrt"),
        FieldSpec("system_type", allowed=("delta_isolated", "grounded_wye", "other")),
        FieldSpec("topology", allowed=("radial", "ring", "meshed")),
        FieldSpec("mt_nominal_kv", "number", minimum=0),
        FieldSpec("source"),
    ),
    "market_history": (
        FieldSpec("year", "integer"),
        FieldSpec("system_code"),
        FieldSpec("voltage_level", allowed=("MT", "BT")),
        FieldSpec(
            "consumption_sector",
            allowed=("residential", "commercial", "industrial", "public_lighting", "other"),
        ),
        FieldSpec("market_type", allowed=("regulated", "free")),
        FieldSpec("energy_mwh", "number", minimum=0, unit="MWh"),
        FieldSpec("maximum_demand_mw", "number", minimum=0, unit="MW"),
        FieldSpec("load_factor", "number", required=False, minimum=0, maximum=1),
        FieldSpec("losses_mwh", "number", required=False, minimum=0, unit="MWh"),
        FieldSpec("source"),
    ),
    "demand_drivers": (
        FieldSpec("driver_id"),
        FieldSpec("system_code"),
        FieldSpec(
            "driver_type", allowed=("socioeconomic", "future_electrification", "large_customer")
        ),
        FieldSpec("year", "integer"),
        FieldSpec("variable"),
        FieldSpec("value", "number"),
        FieldSpec("unit"),
        FieldSpec("source"),
    ),
    "losses": (
        FieldSpec("year", "integer"),
        FieldSpec("system_code"),
        FieldSpec("voltage_level", allowed=("MT", "BT")),
        FieldSpec("loss_type", allowed=("technical", "nontechnical")),
        FieldSpec("energy_mwh", "number", minimum=0, unit="MWh"),
        FieldSpec("power_mw", "number", minimum=0, unit="MW"),
        FieldSpec("vad_recognized_pct", "number", minimum=0, maximum=1),
        FieldSpec("source"),
    ),
    "load_points": (
        FieldSpec("code"),
        FieldSpec("system_code"),
        FieldSpec("easting_m", "number", minimum=100000, maximum=900000, unit="m"),
        FieldSpec("northing_m", "number", minimum=0, maximum=10000000, unit="m"),
        FieldSpec("utm_zone", "integer", minimum=1, maximum=60),
        FieldSpec("hemisphere", allowed=("N", "S")),
        FieldSpec("demand_mw", "number", minimum=0, unit="MW"),
        FieldSpec("concentrated", "boolean"),
        FieldSpec("is_public_lighting", "boolean"),
        FieldSpec("source"),
    ),
    "assets": (
        FieldSpec("element"),
        FieldSpec("pf_class"),
        FieldSpec("system_code"),
        FieldSpec(
            "inventory_class",
            allowed=(
                "mt_overhead_network",
                "mt_underground_network",
                "protection_switching",
                "poles",
                "distribution_substations",
                "bt_sp_network",
                "bt_ap_network",
                "public_lighting_equipment",
            ),
        ),
        FieldSpec("owner"),
        FieldSpec("quantity", "number", minimum=0),
        FieldSpec("length_km", "number", minimum=0, unit="km"),
        FieldSpec("capacity_kva", "number", minimum=0, unit="kVA"),
        FieldSpec("age_years", "number", minimum=0),
        FieldSpec("condition"),
        FieldSpec("standardized", "boolean"),
        FieldSpec("safety_status"),
        FieldSpec("technology", required=False),
        FieldSpec("source"),
    ),
    "network_topology": (
        FieldSpec("element"),
        FieldSpec("pf_class"),
        FieldSpec("system_code"),
        FieldSpec("from_bus"),
        FieldSpec("to_bus"),
        FieldSpec("normally_closed", "boolean"),
        FieldSpec("phases"),
        FieldSpec("nominal_kv", "number", minimum=0),
        FieldSpec("rated_current_a", "number", minimum=0, unit="A"),
        FieldSpec("source"),
    ),
    "protection_switching": (
        FieldSpec("element"),
        FieldSpec("pf_class"),
        FieldSpec("system_code"),
        FieldSpec("upstream_device", required=False),
        FieldSpec("downstream_device", required=False),
        FieldSpec("curve"),
        FieldSpec("pickup_a", "number", minimum=0, unit="A"),
        FieldSpec("time_dial", "number", minimum=0),
        FieldSpec("interrupting_capacity_ka", "number", minimum=0, unit="kA"),
        FieldSpec("switching_time_min", "number", minimum=0, unit="min"),
        FieldSpec("source"),
    ),
    "reliability": (
        FieldSpec("element"),
        FieldSpec("system_code"),
        FieldSpec("failure_rate_per_year", "number", minimum=0),
        FieldSpec("mttr_hours", "number", minimum=0, unit="h"),
        FieldSpec("customers", "integer", minimum=0),
        FieldSpec("annual_interruptions", "number", minimum=0),
        FieldSpec("annual_interruption_hours", "number", minimum=0, unit="h"),
        FieldSpec("source"),
    ),
    "scenarios": (
        FieldSpec("scenario_id"),
        FieldSpec("pf_study_case"),
        FieldSpec("horizon_year", "integer", minimum=0, maximum=20),
        FieldSpec(
            "operating_state",
            allowed=("normal", "contingency_n1", "minimum_demand", "maximum_demand", "high_der"),
        ),
        FieldSpec("probability", "number", minimum=0, maximum=1),
        FieldSpec("demand_multiplier", "number", minimum=0),
        FieldSpec("generation_multiplier", "number", minimum=0),
        FieldSpec("source"),
    ),
    "project_costs": (
        FieldSpec("project_code"),
        FieldSpec(
            "cost_nature",
            allowed=(
                "materials",
                "stock",
                "labor",
                "transport_equipment",
                "engineering",
                "general_expenses",
                "intercalary_interest",
            ),
        ),
        FieldSpec(
            "cost_component",
            allowed=(
                "linea_primaria",
                "red_primaria",
                "reforzamiento_lp_rp",
                "proteccion_seccionamiento",
                "subestaciones_distribucion",
                "red_secundaria_sp",
                "red_secundaria_ap",
                "equipos_alumbrado_publico",
                "conexiones_ser",
            ),
        ),
        FieldSpec("cost_item"),
        FieldSpec("quantity", "number", minimum=0),
        FieldSpec("unit"),
        FieldSpec("unit_cost", "number", minimum=0),
        FieldSpec("currency"),
        FieldSpec("price_base_year", "integer"),
        FieldSpec("includes_igv", "boolean"),
        FieldSpec("source_date", "date"),
        FieldSpec("source"),
    ),
    "projects": (
        FieldSpec("code"),
        FieldSpec("name"),
        FieldSpec("system_code"),
        FieldSpec(
            "rubric",
            allowed=(
                "ampliacion_y_reforzamiento",
                "mejoramiento",
                "remodelacion",
                "innovacion_tecnologica_y_eficiencia_energetica",
                "seguridad_electrica_y_seguridad_de_suministro",
            ),
        ),
        FieldSpec("horizon_year", "integer", minimum=4, maximum=7),
        FieldSpec("department"),
        FieldSpec("province"),
        FieldSpec("district"),
        FieldSpec("objective"),
        FieldSpec("scope"),
        FieldSpec("users", "integer", minimum=0),
        FieldSpec("demand_kw", "number", minimum=0, unit="kW"),
        FieldSpec("energy_kwh", "number", minimum=0, unit="kWh"),
        FieldSpec("easting_m", "number", minimum=100000, maximum=900000),
        FieldSpec("northing_m", "number", minimum=0, maximum=10000000),
        FieldSpec("utm_zone", "integer", minimum=1, maximum=60),
        FieldSpec("hemisphere", allowed=("N", "S")),
        FieldSpec("map_scale"),
        FieldSpec("technical_evidence_file"),
        FieldSpec("current_demand_vad_recognized", "boolean"),
        FieldSpec("source"),
    ),
    "project_economics": (
        FieldSpec("project_code"),
        FieldSpec("annual_om", "number", minimum=0),
        FieldSpec("annual_loss_cost", "number", minimum=0),
        FieldSpec("annual_quality_cost", "number", minimum=0),
        FieldSpec("annual_benefit", "number", minimum=0),
        FieldSpec("life_years", "integer", minimum=1),
        FieldSpec("source"),
    ),
    "budgets": (
        FieldSpec("horizon_year", "integer", minimum=4, maximum=7),
        FieldSpec("amount", "number", minimum=0),
        FieldSpec("currency"),
        FieldSpec("source"),
    ),
    "long_term_alternatives": (
        FieldSpec("code"),
        FieldSpec("name"),
        FieldSpec("system_code"),
        FieldSpec(
            "rubric",
            allowed=(
                "ampliacion_y_reforzamiento",
                "mejoramiento",
                "remodelacion",
                "innovacion_tecnologica_y_eficiencia_energetica",
                "seguridad_electrica_y_seguridad_de_suministro",
            ),
        ),
        FieldSpec("horizon_year", "integer", minimum=4, maximum=20),
        FieldSpec("users", "integer", minimum=0),
        FieldSpec("demand_kw", "number", minimum=0),
        FieldSpec("energy_kwh", "number", minimum=0),
        FieldSpec("mt_network_km", "number", minimum=0),
        FieldSpec("sed_kva", "number", minimum=0),
        FieldSpec("bt_network_km", "number", minimum=0),
        FieldSpec("technical_evidence_file"),
        FieldSpec("economic_evidence_file"),
        FieldSpec("user_benefits"),
        FieldSpec("source"),
    ),
    "project_technical": (
        FieldSpec("project_code"),
        FieldSpec("technology"),
        FieldSpec("parameter"),
        FieldSpec("value"),
        FieldSpec("unit"),
        FieldSpec("source"),
    ),
    "project_schedule": (
        FieldSpec("project_code"),
        FieldSpec("activity"),
        FieldSpec("start_month", "integer", minimum=1, maximum=12),
        FieldSpec("end_month", "integer", minimum=1, maximum=12),
        FieldSpec("responsible"),
        FieldSpec("predecessor", required=False),
    ),
    "review": (
        FieldSpec("reviewer_name"),
        FieldSpec("professional_license"),
        FieldSpec("specialty"),
        FieldSpec("organization"),
        FieldSpec("decision", allowed=("approved", "approved_with_observations", "rejected")),
        FieldSpec("observations", required=False),
        FieldSpec("review_date", "date"),
        FieldSpec("signature_file"),
    ),
}


def schema_dictionary() -> list[dict[str, Any]]:
    return [
        {
            "file": file_name,
            "field": spec.name,
            "type": spec.kind,
            "required": spec.required,
            "allowed": "|".join(spec.allowed),
            "minimum": spec.minimum,
            "maximum": spec.maximum,
            "unit": spec.unit,
        }
        for file_name, specs in SCHEMAS.items()
        for spec in specs
    ]


def write_csv_templates(directory: str | Path) -> list[Path]:
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for name, fields in SCHEMAS.items():
        path = target / f"{name}.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerow([field.name for field in fields])
        paths.append(path)
    dictionary = target / "data_dictionary.csv"
    rows = schema_dictionary()
    with dictionary.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    paths.append(dictionary)
    return paths


def _parse(value: str, spec: FieldSpec) -> Any:
    text = value.strip()
    if not text:
        return None
    if spec.kind == "integer":
        number = float(text)
        if not number.is_integer():
            raise ValueError("expected integer")
        return int(number)
    if spec.kind == "number":
        number = float(text)
        if not math.isfinite(number):
            raise ValueError("expected finite number")
        return number
    if spec.kind == "boolean":
        normalized = text.lower()
        if normalized not in {"true", "false", "1", "0", "yes", "no", "si", "sí"}:
            raise ValueError("expected boolean")
        return normalized in {"true", "1", "yes", "si", "sí"}
    if spec.kind == "date":
        date.fromisoformat(text)
        return text
    return text


def load_and_validate_real_data(directory: str | Path) -> dict[str, Any]:
    root = Path(directory)
    data: dict[str, list[dict[str, Any]]] = {}
    errors: list[dict[str, Any]] = []
    checksums: dict[str, str | None] = {}
    for name, specs in SCHEMAS.items():
        path = root / f"{name}.csv"
        checksums[path.name] = file_sha256(path)
        if not path.is_file():
            errors.append({"file": path.name, "error": "missing_file"})
            data[name] = []
            continue
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            headers = set(reader.fieldnames or ())
            expected = {field.name for field in specs}
            for column in sorted(expected - headers):
                errors.append({"file": path.name, "column": column, "error": "missing_column"})
            rows: list[dict[str, Any]] = []
            for line, raw in enumerate(reader, start=2):
                parsed: dict[str, Any] = {}
                for spec in specs:
                    try:
                        parsed[spec.name] = _parse(str(raw.get(spec.name) or ""), spec)
                    except (TypeError, ValueError) as exc:
                        errors.append(
                            {
                                "file": path.name,
                                "line": line,
                                "column": spec.name,
                                "error": str(exc),
                            }
                        )
                        continue
                    value = parsed.get(spec.name)
                    if spec.required and value is None:
                        errors.append(
                            {
                                "file": path.name,
                                "line": line,
                                "column": spec.name,
                                "error": "required",
                            }
                        )
                    if value is not None and spec.allowed and str(value) not in spec.allowed:
                        errors.append(
                            {
                                "file": path.name,
                                "line": line,
                                "column": spec.name,
                                "error": "not_allowed",
                                "allowed": list(spec.allowed),
                            }
                        )
                    if (
                        isinstance(value, (int, float))
                        and spec.minimum is not None
                        and value < spec.minimum
                    ):
                        errors.append(
                            {
                                "file": path.name,
                                "line": line,
                                "column": spec.name,
                                "error": "below_minimum",
                            }
                        )
                    if (
                        isinstance(value, (int, float))
                        and spec.maximum is not None
                        and value > spec.maximum
                    ):
                        errors.append(
                            {
                                "file": path.name,
                                "line": line,
                                "column": spec.name,
                                "error": "above_maximum",
                            }
                        )
                rows.append(parsed)
            data[name] = rows
    systems = {row.get("system_code") for row in data.get("systems", [])}
    for table in (
        "market_history",
        "demand_drivers",
        "losses",
        "load_points",
        "assets",
        "network_topology",
        "protection_switching",
        "reliability",
        "projects",
        "long_term_alternatives",
    ):
        for index, row in enumerate(data.get(table, []), start=2):
            if row.get("system_code") not in systems:
                errors.append(
                    {
                        "file": f"{table}.csv",
                        "line": index,
                        "column": "system_code",
                        "error": "unknown_system",
                    }
                )
    projects = {row.get("code") for row in data.get("projects", [])}
    for table in (
        "project_costs",
        "project_economics",
        "project_technical",
        "project_schedule",
    ):
        for index, row in enumerate(data.get(table, []), start=2):
            if row.get("project_code") not in projects:
                errors.append(
                    {
                        "file": f"{table}.csv",
                        "line": index,
                        "column": "project_code",
                        "error": "unknown_project",
                    }
                )
    for index, row in enumerate(data.get("project_schedule", []), start=2):
        start, end = row.get("start_month"), row.get("end_month")
        if isinstance(start, int) and isinstance(end, int) and end < start:
            errors.append(
                {"file": "project_schedule.csv", "line": index, "error": "end_before_start"}
            )
    long_term_years = {row.get("horizon_year") for row in data.get("long_term_alternatives", [])}
    missing_long_term = sorted({4, 8, 12, 16, 20} - long_term_years)
    if missing_long_term:
        errors.append(
            {
                "file": "long_term_alternatives.csv",
                "error": "missing_required_horizon_years",
                "years": missing_long_term,
            }
        )
    budget_years = {row.get("horizon_year") for row in data.get("budgets", [])}
    missing_budget_years = sorted({4, 5, 6, 7} - budget_years)
    if missing_budget_years:
        errors.append(
            {
                "file": "budgets.csv",
                "error": "missing_required_horizon_years",
                "years": missing_budget_years,
            }
        )
    assets = {row.get("element") for row in data.get("assets", [])}
    for table in ("network_topology", "protection_switching", "reliability"):
        for index, row in enumerate(data.get(table, []), start=2):
            if row.get("element") not in assets:
                errors.append(
                    {
                        "file": f"{table}.csv",
                        "line": index,
                        "column": "element",
                        "error": "unknown_asset",
                    }
                )
    metadata = data.get("metadata") or []
    if len(metadata) != 1:
        errors.append({"file": "metadata.csv", "error": "exactly_one_row_required"})
    if metadata:
        base_year = metadata[0].get("base_year")
        history_years = {row.get("year") for row in data.get("market_history", [])}
        if isinstance(base_year, int):
            missing = sorted(set(range(base_year - 9, base_year + 1)) - history_years)
            if missing:
                errors.append(
                    {
                        "file": "market_history.csv",
                        "error": "missing_10_year_history",
                        "years": missing,
                    }
                )
    return {
        "status": "complete" if not errors else "invalid",
        "complete": not errors,
        "data": data,
        "errors": errors,
        "checksums": checksums,
    }


def write_validation_report(result: Mapping[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return target
