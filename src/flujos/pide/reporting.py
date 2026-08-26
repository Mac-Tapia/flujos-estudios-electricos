"""Art. 16-19: formatos 01-15 y manifiesto de entregables PIDE."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

FORMAT_COLUMNS: dict[int, tuple[str, ...]] = {
    1: (
        "company",
        "system_code",
        "system_name",
        "sector",
        "horizon_year",
        "calendar_year",
        "energy_mwh",
        "energy_growth_rate",
        "maximum_demand_mw",
        "demand_growth_rate",
        "load_factor",
        "voltage_level",
    ),
    2: (
        "company",
        "system_code",
        "sector",
        "inventory_class",
        "owner",
        "quantity",
        "length_km",
        "capacity_kva",
        "material",
        "technology",
    ),
    3: (
        "company",
        "system_code",
        "sector",
        "transformation_center",
        "feeder",
        "nominal_kv",
        "maximum_demand_mw",
        "power_factor",
        "load_factor",
        "length_km",
        "maximum_voltage_drop_pct",
    ),
    4: (
        "company",
        "system_code",
        "sector",
        "transformation_center",
        "feeder",
        "sed",
        "nominal_kv",
        "maximum_demand_mw",
        "power_factor",
        "load_factor",
        "length_km",
        "maximum_voltage_drop_pct",
    ),
    5: (
        "company",
        "system_code",
        "sector",
        "voltage_level",
        "technical_energy_pct",
        "nontechnical_energy_pct",
        "total_energy_pct",
        "technical_power_pct",
        "nontechnical_power_pct",
        "total_power_pct",
    ),
    6: (
        "company",
        "system_code",
        "sector",
        "transformation_center",
        "feeder",
        "saifi",
        "saidi_h",
        "n_interruptions_customer",
        "d_duration_h_customer",
    ),
    7: (
        "company",
        "system_code",
        "sector",
        "horizon_year",
        "rubric",
        "alternative_code",
        "alternative_name",
        "users",
        "demand_kw",
        "energy_kwh",
        "mt_network_km",
        "sed_kva",
        "bt_network_km",
        "total_cost",
        "cost_per_kw",
        "cost_per_kwh",
        "cost_per_user",
        "cost_per_km",
    ),
    8: (
        "company",
        "system_code",
        "sector",
        "horizon_year",
        "rubric",
        "alternative_code",
        "alternative_name",
        "users",
        "demand_kw",
        "energy_kwh",
        "mt_network_km",
        "sed_kva",
        "bt_network_km",
    ),
    9: (
        "company",
        "system_code",
        "sector",
        "horizon_year",
        "rubric",
        "alternative_code",
        "alternative_name",
        "total_cost",
        "cost_per_kw",
        "cost_per_kwh",
        "cost_per_user",
        "cost_per_km",
        "van",
        "annual_cost",
        "tir",
    ),
    10: (
        "company",
        "execution_year",
        "rubric",
        "users",
        "demand_kw",
        "energy_kwh",
        "mt_network_km",
        "sed_kva",
        "bt_network_km",
        "investment_cost",
        "investment_annuity",
        "annual_om",
        "annual_cost",
    ),
    11: (
        "company",
        "system_code",
        "sector",
        "execution_year",
        "rubric",
        "users",
        "demand_kw",
        "energy_kwh",
        "mt_network_km",
        "sed_kva",
        "bt_network_km",
        "investment_cost",
        "investment_annuity",
        "annual_om",
        "annual_cost",
    ),
    12: (
        "company",
        "system_code",
        "sector",
        "horizon_year",
        "rubric",
        "project_code",
        "project_name",
        "users",
        "demand_kw",
        "energy_kwh",
        "mt_network_km",
        "sed_kva",
        "bt_network_km",
        "investment_cost",
        "investment_annuity",
        "annual_om",
        "annual_cost",
    ),
    13: (
        "company",
        "system_code",
        "sector",
        "horizon_year",
        "rubric",
        "project_code",
        "project_name",
        "linea_primaria",
        "red_primaria",
        "reforzamiento_lp_rp",
        "proteccion_seccionamiento",
        "subestaciones_distribucion",
        "red_secundaria_sp",
        "red_secundaria_ap",
        "equipos_alumbrado_publico",
        "conexiones_ser",
        "investment_cost",
        "cost_per_kw",
        "cost_per_kwh",
        "cost_per_user",
        "cost_per_km",
    ),
    14: (
        "company",
        "system_code",
        "sector",
        "horizon_year",
        "rubric",
        "project_code",
        "project_name",
        "department",
        "province",
        "district",
        "objective",
        "scope",
        "technical_specifications",
        "users",
        "demand_kw",
        "energy_kwh",
        "mt_network_km",
        "sed_kva",
        "bt_sp_network_km",
        "bt_ap_network_km",
    ),
    15: (
        "company",
        "system_code",
        "sector",
        "horizon_year",
        "rubric",
        "project_code",
        "project_name",
        "materials",
        "stock",
        "labor",
        "transport_equipment",
        "direct_cost",
        "engineering",
        "general_expenses",
        "intercalary_interest",
        "indirect_cost",
        "investment_cost",
    ),
}


def build_format_rows(plan: Mapping[str, Any]) -> dict[int, list[dict[str, Any]]]:
    """Transforma el resultado canónico en las filas de los Formatos 01-15."""
    company = plan.get("company")
    rows: dict[int, list[dict[str, Any]]] = {number: [] for number in range(1, 16)}
    for record in (plan.get("market") or {}).get("records") or []:
        rows[1].append({"company": company, **record})
    for asset in (plan.get("inventory") or {}).get("records") or []:
        rows[2].append({"company": company, **asset})
    studies = (plan.get("diagnosis") or {}).get("source_results") or {}
    mapping = {3: "mt_voltage", 4: "bt_voltage", 5: "technical_losses", 6: "reliability"}
    for number, study in mapping.items():
        payload = studies.get(study) or {}
        for record in payload.get("records") or []:
            rows[number].append({"company": company, **record})
    for alternative in plan.get("long_term_alternatives") or []:
        preliminary = alternative.get("preliminary_economic_evaluation") or {}
        rows[7].append(
            {
                "company": company,
                **alternative,
                "alternative_code": alternative.get("code"),
                "alternative_name": alternative.get("name"),
                "total_cost": preliminary.get("total_cost"),
                "cost_per_kw": preliminary.get("cost_per_kw"),
                "cost_per_kwh": preliminary.get("cost_per_kwh"),
                "cost_per_user": preliminary.get("cost_per_user"),
                "cost_per_km": preliminary.get("cost_per_km"),
            }
        )
    projects = list(plan.get("evaluated_projects") or [])
    for project in projects:
        economic = project.get("economic_evaluation") or {}
        metrics = economic.get("metrics") or {}
        components = economic.get("cost_components") or {}
        breakdown = economic.get("direct_indirect_breakdown") or {}
        base = {
            "company": company,
            "system_code": project.get("system_code"),
            "sector": project.get("sector"),
            "horizon_year": project.get("horizon_year"),
            "rubric": project.get("rubric"),
            "project_code": project.get("code"),
            "project_name": project.get("name"),
            "alternative_code": project.get("code"),
            "alternative_name": project.get("name"),
            "users": project.get("users"),
            "demand_kw": project.get("demand_kw"),
            "energy_kwh": project.get("energy_kwh"),
            "mt_network_km": project.get("mt_network_km"),
            "sed_kva": project.get("sed_kva"),
            "bt_network_km": float(project.get("bt_sp_network_km") or 0)
            + float(project.get("bt_ap_network_km") or 0),
            "total_cost": metrics.get("investment_cost"),
            "investment_cost": metrics.get("investment_cost"),
            "investment_annuity": metrics.get("annualized_investment"),
            "annual_om": metrics.get("annual_om"),
            "annual_cost": metrics.get("annual_cost"),
            "cost_per_kw": metrics.get("cost_per_kw"),
            "cost_per_kwh": metrics.get("cost_per_kwh"),
            "cost_per_user": metrics.get("cost_per_user"),
            "cost_per_km": metrics.get("cost_per_km"),
            "van": metrics.get("net_present_value"),
            "tir": metrics.get("internal_rate_of_return"),
        }
        rows[8].append(base.copy())
        rows[9].append(base.copy())
        rows[12].append(base.copy())
        rows[13].append({**base, **components})
        location = project.get("location") or {}
        rows[14].append(
            {
                **base,
                **location,
                "objective": project.get("objective"),
                "scope": project.get("scope"),
                "technical_specifications": project.get("technical_specifications"),
                "bt_sp_network_km": project.get("bt_sp_network_km"),
                "bt_ap_network_km": project.get("bt_ap_network_km"),
            }
        )
        direct_cost = sum(
            float(breakdown.get(k) or 0)
            for k in ("materials", "stock", "labor", "transport_equipment")
        )
        indirect_cost = sum(
            float(breakdown.get(k) or 0)
            for k in ("engineering", "general_expenses", "intercalary_interest")
        )
        rows[15].append(
            {**base, **breakdown, "direct_cost": direct_cost, "indirect_cost": indirect_cost}
        )
    selected = list((plan.get("portfolio") or {}).get("selected") or [])
    for project in selected:
        economic = project.get("economic_evaluation") or {}
        metrics = economic.get("metrics") or {}
        summary = {
            "company": company,
            "system_code": project.get("system_code"),
            "sector": project.get("sector"),
            "execution_year": project.get("horizon_year"),
            "rubric": project.get("rubric"),
            "users": project.get("users"),
            "demand_kw": project.get("demand_kw"),
            "energy_kwh": project.get("energy_kwh"),
            "mt_network_km": project.get("mt_network_km"),
            "sed_kva": project.get("sed_kva"),
            "bt_network_km": float(project.get("bt_sp_network_km") or 0)
            + float(project.get("bt_ap_network_km") or 0),
            "investment_cost": metrics.get("investment_cost"),
            "investment_annuity": metrics.get("annualized_investment"),
            "annual_om": metrics.get("annual_om"),
            "annual_cost": metrics.get("annual_cost"),
        }
        rows[10].append(summary.copy())
        rows[11].append(summary.copy())
    return rows


def _flatten(value: Any) -> Any:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True)
        if isinstance(value, (dict, list, tuple))
        else value
    )


def write_formats_workbook(
    format_rows: Mapping[int, Iterable[Mapping[str, Any]]], path: str | Path
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    workbook.remove(workbook.active)
    for number in range(1, 16):
        sheet = workbook.create_sheet(f"Formato {number:02d}")
        columns = FORMAT_COLUMNS[number]
        sheet.append(list(columns))
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.alignment = Alignment(wrap_text=True)
        for row in format_rows.get(number, []):
            sheet.append([_flatten(row.get(column)) for column in columns])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index, column in enumerate(columns, 1):
            sheet.column_dimensions[sheet.cell(1, index).column_letter].width = min(
                45, max(12, len(column) + 2)
            )
    workbook.save(target)
    return target


def deliverables_manifest(
    *, formats_complete: bool, projects: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    projects = list(projects)
    requirements = {
        "executive_summary": False,
        "long_term_report": False,
        "pide_report": False,
        "formats_01_15": formats_complete,
        "editable_database": formats_complete,
        "technical_simulation_support": all(bool(p.get("technical_evaluation")) for p in projects),
        "detailed_investment_costs": all(
            bool((p.get("economic_evaluation") or {}).get("cost_components")) for p in projects
        ),
        "detailed_om_costs": all(
            bool(
                (p.get("economic_evaluation") or {}).get("metrics", {}).get("annual_om") is not None
            )
            for p in projects
        ),
        "georeferenced_a3_plans": all(bool(p.get("georeferenced_a3_plan")) for p in projects),
        "single_line_diagrams": all(bool(p.get("single_line_diagram")) for p in projects),
        "gantt_schedules": all(bool(p.get("schedule")) for p in projects),
        "integrated_pdf": False,
        "responsible_signature": False,
    }
    missing = sorted(key for key, value in requirements.items() if not value)
    return {
        "status": "complete" if not missing else "incomplete",
        "requirements": requirements,
        "missing": missing,
    }
