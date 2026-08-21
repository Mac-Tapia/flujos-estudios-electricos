"""Entregables PDF: plano A3, Gantt e informe PIDE integrado."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _safe(value: Any) -> str:
    return "-" if value in (None, "") else str(value)


def generate_gantt(project: Mapping[str, Any], path: str | Path) -> Path:
    schedule = list(project.get("schedule") or [])
    if not schedule:
        raise ValueError("El proyecto no tiene cronograma")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    months = list(range(1, 13))
    data = [["Actividad", *[f"M{month}" for month in months]]]
    for item in schedule:
        start = int(item.get("start_month") or item.get("month") or 0)
        end = int(item.get("end_month") or start)
        if not 1 <= start <= end <= 12:
            raise ValueError("Los meses del Gantt deben estar entre 1 y 12")
        data.append(
            [
                _safe(item.get("activity")),
                *[("X" if start <= month <= end else "") for month in months],
            ]
        )
    doc = SimpleDocTemplate(
        str(target),
        pagesize=landscape(A4),
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
    )
    styles = getSampleStyleSheet()
    table = Table(data, repeatRows=1, colWidths=[65 * mm, *([13 * mm] * 12)])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E78")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ]
        )
    )
    doc.build(
        [
            Paragraph(
                f"Cronograma Gantt - {_safe(project.get('code'))} {_safe(project.get('name'))}",
                styles["Title"],
            ),
            Spacer(1, 8 * mm),
            table,
        ]
    )
    return target


def generate_a3_location_plan(project: Mapping[str, Any], path: str | Path) -> Path:
    """Plano esquemático georreferenciado; exige UTM real y CRS declarado."""
    location = project.get("location") or {}
    easting, northing = location.get("easting_m"), location.get("northing_m")
    zone, hemisphere = location.get("utm_zone"), str(location.get("hemisphere") or "").upper()
    if (
        not isinstance(easting, (int, float))
        or not isinstance(northing, (int, float))
        or not 1 <= int(zone or 0) <= 60
        or hemisphere not in {"N", "S"}
    ):
        raise ValueError("El plano A3 exige coordenadas UTM WGS84 reales")
    scale = int(location.get("map_scale") or 25_000)
    if scale not in {25_000, 50_000, 100_000}:
        raise ValueError("Escala PIDE inválida")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas = Canvas(str(target), pagesize=landscape(A3))
    width, height = landscape(A3)
    canvas.setFont("Helvetica-Bold", 15)
    canvas.drawString(
        20 * mm, height - 18 * mm, f"Plano de ubicación y unifilar - {_safe(project.get('code'))}"
    )
    canvas.setFont("Helvetica", 9)
    canvas.drawString(
        20 * mm, height - 25 * mm, f"WGS84 / UTM zona {zone}{hemisphere} - Escala 1:{scale}"
    )
    margin, box_y, box_h = 20 * mm, 35 * mm, height - 70 * mm
    canvas.rect(margin, box_y, width - 2 * margin, box_h)
    cx, cy = width / 2, box_y + box_h / 2
    canvas.setStrokeColor(colors.HexColor("#1F4E78"))
    canvas.setLineWidth(2)
    canvas.line(cx - 90 * mm, cy, cx + 90 * mm, cy)
    canvas.circle(cx, cy, 4 * mm)
    canvas.setFillColor(colors.HexColor("#C00000"))
    canvas.circle(cx, cy, 2.5 * mm, stroke=0, fill=1)
    canvas.setFillColor(colors.black)
    canvas.drawString(cx + 6 * mm, cy + 3 * mm, _safe(project.get("name")))
    canvas.drawString(
        cx + 6 * mm, cy - 3 * mm, f"E={float(easting):.2f} m; N={float(northing):.2f} m"
    )
    canvas.drawString(margin, 20 * mm, "Requiere revisión y firma del responsable.")
    canvas.showPage()
    canvas.save()
    return target


def _project_story(project: Mapping[str, Any], styles: Mapping[str, Any]) -> list[Any]:
    metrics = (project.get("economic_evaluation") or {}).get("metrics") or {}
    location = project.get("location") or {}
    technical = [
        ["Código", _safe(project.get("code")), "Rubro", _safe(project.get("rubric"))],
        ["Nombre", _safe(project.get("name")), "Año", _safe(project.get("horizon_year"))],
        [
            "Ubicación",
            ", ".join(_safe(location.get(k)) for k in ("district", "province", "department")),
            "Sistema",
            _safe(project.get("system_code")),
        ],
        ["Objetivo", _safe(project.get("objective")), "Alcance", _safe(project.get("scope"))],
        ["Usuarios", _safe(project.get("users")), "Demanda kW", _safe(project.get("demand_kw"))],
    ]
    economic = [
        ["Inversión", _safe(metrics.get("investment_cost"))],
        ["Anualidad", _safe(metrics.get("annualized_investment"))],
        ["COyM", _safe(metrics.get("annual_om"))],
        ["Costo anual", _safe(metrics.get("annual_cost"))],
        ["VAN", _safe(metrics.get("net_present_value"))],
        ["TIR", _safe(metrics.get("internal_rate_of_return"))],
    ]
    style = TableStyle(
        [
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#D9EAF7")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
    )
    first, second = (
        Table(technical, colWidths=[28 * mm, 58 * mm, 28 * mm, 58 * mm]),
        Table(economic, colWidths=[45 * mm, 55 * mm]),
    )
    first.setStyle(style)
    second.setStyle(style)
    return [
        Paragraph(f"Ficha técnica - {_safe(project.get('code'))}", styles["Heading2"]),
        first,
        Spacer(1, 5 * mm),
        Paragraph("Ficha económica", styles["Heading3"]),
        second,
    ]


def generate_integrated_report(plan: Mapping[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Centered", parent=styles["Title"], alignment=TA_CENTER))
    story: list[Any] = [
        Paragraph("Estudio de Planeamiento Eléctrico de Largo Plazo y PIDE", styles["Centered"]),
        Paragraph(_safe(plan.get("company")), styles["Heading2"]),
        Spacer(1, 8 * mm),
    ]
    sections = [
        ("Objetivo", "Formular, evaluar, priorizar y seleccionar inversiones de distribución."),
        ("Criterios y metodologías", _safe(plan.get("section_status"))),
        ("Análisis del mercado eléctrico", _safe((plan.get("market") or {}).get("method"))),
        ("Diagnóstico", _safe((plan.get("diagnosis") or {}).get("issues"))),
        (
            "Formulación de alternativas",
            f"Proyectos evaluados: {len(plan.get('evaluated_projects') or [])}",
        ),
        ("Evaluación técnica", "Alternativas incompletas o con regresiones bloqueadas."),
        ("Evaluación económica", "Inversión, COyM, pérdidas, calidad, VAN, costo anual y TIR."),
        ("Priorización y selección", _safe((plan.get("portfolio") or {}).get("weights"))),
        (
            "Propuesta del PIDE",
            f"Proyectos seleccionados: {len((plan.get('portfolio') or {}).get('selected') or [])}",
        ),
    ]
    for title, body in sections:
        story.extend(
            [
                Paragraph(title, styles["Heading1"]),
                Paragraph(body, styles["BodyText"]),
                Spacer(1, 3 * mm),
            ]
        )
    for project in (plan.get("portfolio") or {}).get("selected") or []:
        story.append(PageBreak())
        story.extend(_project_story(project, styles))
    SimpleDocTemplate(
        str(target),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    ).build(story)
    return target


def generate_project_documents(
    projects: Iterable[Mapping[str, Any]], output_dir: str | Path
) -> dict[str, Any]:
    target = Path(output_dir)
    produced: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for project in projects:
        code = str(project.get("code") or "project")
        record: dict[str, str] = {"code": code}
        for kind, generator in (("gantt", generate_gantt), ("a3_plan", generate_a3_location_plan)):
            try:
                record[kind] = str(generator(project, target / f"{code}_{kind}.pdf"))
            except ValueError as exc:
                errors.append({"code": code, "document": kind, "error": str(exc)})
        produced.append(record)
    return {
        "status": "complete" if produced and not errors else "incomplete",
        "documents": produced,
        "errors": errors,
    }
