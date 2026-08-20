"""
Exportación de resultados indexados por año/escenario a CSV, JSON, DataFrame y Excel.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from flujos import config
from flujos.contracts import infer_status, runtime_metadata


def _flatten_records(consolidated: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    project = consolidated.get("project", config.POWERFACTORY_PROJECT_NAME)
    scenarios = consolidated.get("scenarios") or {}
    for scenario_name, studies in scenarios.items():
        if not isinstance(studies, dict):
            continue
        for study_type, payload in studies.items():
            if not isinstance(payload, dict):
                continue
            base = {
                "project": project,
                "scenario": scenario_name,
                "study": study_type,
                "ok": payload.get("ok"),
                "status": infer_status(payload).value,
                "message": payload.get("message", ""),
                "error": payload.get("error", ""),
                "n_violations": len(payload.get("violations") or []),
            }
            records = payload.get("records") or []
            if not records:
                rows.append({**base, "element": None})
                continue
            for rec in records:
                row = {**base}
                if isinstance(rec, dict):
                    row.update(rec)
                else:
                    row["value"] = rec
                rows.append(row)
    return rows


def to_dataframe(results: dict[str, Any]) -> pd.DataFrame:
    rows = _flatten_records(results)
    if not rows:
        return pd.DataFrame(
            columns=["project", "scenario", "study", "ok", "element"]
        )
    return pd.DataFrame(rows)


def export_csv(results: dict[str, Any], path: Path | None = None) -> Path:
    config.ensure_output_dirs()
    path = path or (config.CSV_DIR / f"studies_{_stamp()}.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    df = to_dataframe(results)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def export_json(results: dict[str, Any], path: Path | None = None) -> Path:
    config.ensure_output_dirs()
    path = path or (config.JSON_DIR / f"studies_{_stamp()}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    return path


def export_excel(
    results: dict[str, Any],
    path: Path | None = None,
    *,
    layout: str = "by_study",
    max_rows_per_sheet: int = 50_000,
) -> Path:
    """
    Escribe .xlsx consolidado.

    layout:
      - by_study: una hoja por tipo de estudio (más legible para 6 criterios)
      - by_scenario: una hoja por año/escenario
      - flat: una sola hoja tabular
    """
    config.ensure_output_dirs()
    path = path or (config.EXCEL_DIR / f"studies_{_stamp()}.xlsx")
    path.parent.mkdir(parents=True, exist_ok=True)

    df = to_dataframe(results)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        summary_rows = []
        for scenario, studies in (results.get("scenarios") or {}).items():
            for study, payload in (studies or {}).items():
                if not isinstance(payload, dict):
                    continue
                summary_rows.append(
                    {
                        "project": results.get("project"),
                        "scenario": scenario,
                        "study": study,
                        "ok": payload.get("ok"),
                        "n_records": len(payload.get("records") or []),
                        "n_violations": len(payload.get("violations") or []),
                        "message": payload.get("message") or payload.get("error", ""),
                    }
                )
        pd.DataFrame(summary_rows).to_excel(writer, sheet_name="summary", index=False)

        if layout == "flat" or df.empty:
            df.head(max_rows_per_sheet).to_excel(writer, sheet_name="all_results", index=False)
        elif layout == "by_scenario":
            for scenario, group in df.groupby("scenario"):
                sheet = _safe_sheet(str(scenario))
                group.head(max_rows_per_sheet).to_excel(writer, sheet_name=sheet, index=False)
        else:  # by_study
            for study, group in df.groupby("study"):
                sheet = _safe_sheet(str(study))
                group.head(max_rows_per_sheet).to_excel(writer, sheet_name=sheet, index=False)

        viol_rows = []
        for scenario, studies in (results.get("scenarios") or {}).items():
            for study, payload in (studies or {}).items():
                if not isinstance(payload, dict):
                    continue
                for v in (payload.get("violations") or [])[:500]:
                    viol_rows.append(
                        {"scenario": scenario, "study": study, "violation": v}
                    )
        pd.DataFrame(viol_rows).to_excel(writer, sheet_name="violations", index=False)

    return path


def export_all(
    results: dict[str, Any],
    *,
    stem: str | None = None,
    excel_layout: str = "by_study",
) -> dict[str, Path]:
    stamp = stem or _stamp()
    results.setdefault("metadata", runtime_metadata())
    return {
        "excel": export_excel(
            results,
            config.EXCEL_DIR / f"studies_{stamp}.xlsx",
            layout=excel_layout,
        ),
        "csv": export_csv(results, config.CSV_DIR / f"studies_{stamp}.csv"),
        "json": export_json(results, config.JSON_DIR / f"studies_{stamp}.json"),
    }


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def _safe_sheet(name: str, max_len: int = 31) -> str:
    bad = set(r"[]:*?/\ ")
    cleaned = "".join("_" if c in bad else c for c in name)
    return (cleaned or "sheet")[:max_len]
