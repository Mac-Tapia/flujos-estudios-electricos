"""Carga JSON explícita y exportación reproducible de resultados PIDE."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from .contracts import LoadPoint, LongTermAlternative, MarketRecord, PIDEProject, PIDEStudyInput
from .documents import generate_integrated_report, generate_project_documents
from .reporting import build_format_rows, write_formats_workbook


def study_input_from_mapping(payload: Mapping[str, Any]) -> PIDEStudyInput:
    return PIDEStudyInput(
        company=str(payload.get("company") or ""),
        base_year=int(payload.get("base_year") or 0),
        systems=tuple(payload.get("systems") or ()),
        market_history=tuple(MarketRecord(**row) for row in payload.get("market_history") or ()),
        load_points=tuple(LoadPoint(**row) for row in payload.get("load_points") or ()),
        asset_inventory=tuple(payload.get("asset_inventory") or ()),
        study_results=dict(payload.get("study_results") or {}),
        long_term_alternatives=tuple(
            LongTermAlternative(**row) for row in payload.get("long_term_alternatives") or ()
        ),
        projects=tuple(PIDEProject(**row) for row in payload.get("projects") or ()),
        available_budget_by_year={
            int(k): float(v) for k, v in (payload.get("available_budget_by_year") or {}).items()
        },
        discount_rate=payload.get("discount_rate"),
        currency=payload.get("currency"),
        cost_base_year=payload.get("cost_base_year"),
        cost_sources=tuple(payload.get("cost_sources") or ()),
        responsible=str(payload.get("responsible") or ""),
    )


def load_study_input(path: str | Path) -> PIDEStudyInput:
    with Path(path).open(encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, Mapping):
        raise ValueError("La entrada PIDE debe ser un objeto JSON")
    return study_input_from_mapping(payload)


def export_plan(plan: Mapping[str, Any], output_dir: str | Path) -> dict[str, str]:
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "pide_result.json"
    json_path.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    workbook_path = write_formats_workbook(
        build_format_rows(plan), target / "pide_formatos_01_15.xlsx"
    )
    report_path = generate_integrated_report(plan, target / "pide_informe_integrado.pdf")
    document_result = generate_project_documents(
        (plan.get("portfolio") or {}).get("selected") or [], target / "projects"
    )
    document_manifest = target / "document_manifest.json"
    document_manifest.write_text(
        json.dumps(document_result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "json": str(json_path),
        "formats_workbook": str(workbook_path),
        "integrated_report": str(report_path),
        "document_manifest": str(document_manifest),
    }
