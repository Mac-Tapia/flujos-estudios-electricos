"""
Importación de datos CSV/Excel hacia objetos DigSILENT vía PowerFactoryBridge.

No inventa éxito: solo marca written tras setattr/SetAttribute + verificación.
Si el atributo no existe en la versión PF, registra warning / failed / skipped.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, MutableMapping, Sequence

import pandas as pd

from flujos.studies._helpers import object_name, pf_attr, safe_attr

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- schemas
RELIABILITY_ASSETS_REQUIRED = ("pf_name", "pf_class")
RELIABILITY_LOADS_REQUIRED = ("pf_name",)
DEMAND_LOADS_REQUIRED = ("pf_name",)
DEMAND_GROWTH_REQUIRED = ("year",)
CONNECTION_REQUESTS_REQUIRED = ("name", "p_mw", "bus", "year")

# Candidatos alineados con studies/reliability.py y demand.py (orden de preferencia)
FAILURE_RATE_ATTRS = ("nfail", "fout", "lam", "failrate")
MTTR_ATTRS = ("mttr", "tout", "dur", "trepair")
UNAVAIL_ATTRS = ("unavail",)
CUSTOMERS_ATTRS = ("ciNCust", "nCust", "ncust", "ncustomers")
PRIORITY_ATTRS = ("ciPrio", "priority", "iprio")
P_SET_ATTRS = ("plini", "pgini")
Q_SET_ATTRS = ("qlini", "qgini")
SCALE_ATTRS = ("scale", "pscale")
QSCALE_ATTRS = ("qscale",)


@dataclass
class WriteAttempt:
    status: str  # written | not_found | failed | skipped
    pf_name: str
    pf_class: str | None = None
    field: str | None = None
    attr: str | None = None
    value: Any = None
    message: str = ""
    dry_run: bool = False


@dataclass
class ImportReport:
    dry_run: bool = False
    project: str | None = None
    scenario: str | None = None
    written: list[dict[str, Any]] = field(default_factory=list)
    not_found: list[dict[str, Any]] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sections: dict[str, Any] = field(default_factory=dict)

    def add(self, attempt: WriteAttempt) -> None:
        entry = {
            "pf_name": attempt.pf_name,
            "pf_class": attempt.pf_class,
            "field": attempt.field,
            "attr": attempt.attr,
            "value": attempt.value,
            "message": attempt.message,
            "dry_run": attempt.dry_run,
        }
        bucket = {
            "written": self.written,
            "not_found": self.not_found,
            "failed": self.failed,
            "skipped": self.skipped,
        }.get(attempt.status)
        if bucket is None:
            self.warnings.append(f"Estado desconocido {attempt.status}: {entry}")
            return
        bucket.append(entry)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "project": self.project,
            "scenario": self.scenario,
            "counts": {
                "written": len(self.written),
                "not_found": len(self.not_found),
                "failed": len(self.failed),
                "skipped": len(self.skipped),
                "warnings": len(self.warnings),
            },
            "written": self.written,
            "not_found": self.not_found,
            "failed": self.failed,
            "skipped": self.skipped,
            "warnings": self.warnings,
            "sections": self.sections,
            "pf_attr_candidates": {
                "failure_rate": list(FAILURE_RATE_ATTRS),
                "mttr": list(MTTR_ATTRS),
                "unavailability": list(UNAVAIL_ATTRS),
                "customers": list(CUSTOMERS_ATTRS),
                "priority": list(PRIORITY_ATTRS),
                "p_mw": list(P_SET_ATTRS),
                "q_mvar": list(Q_SET_ATTRS),
                "scale": list(SCALE_ATTRS),
            },
            "unconfirmed_note": (
                "Los nombres exactos de atributos Rel* dependen de la versión "
                "PowerFactory / licencia Reliability. Solo se confirman los que "
                "HasAttribute/getattr aceptan en la sesión activa."
            ),
        }


# --------------------------------------------------------------------------- I/O
def read_table(path: str | Path, *, sheet: str | int | None = 0) -> pd.DataFrame:
    """Lee CSV o Excel a DataFrame (columnas strip, NaN → None lógico)."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"No existe el archivo: {p}")
    suffix = p.suffix.lower()
    if suffix in {".xlsx", ".xls", ".xlsm"}:
        df = pd.read_excel(p, sheet_name=sheet if sheet is not None else 0)
    elif suffix in {".csv", ".txt"}:
        df = pd.read_csv(p)
    else:
        raise ValueError(f"Formato no soportado ({suffix}): {p}")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def validate_columns(
    df: pd.DataFrame, required: Sequence[str], *, label: str
) -> list[str]:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(
            f"{label}: faltan columnas obligatorias {missing}. "
            f"Presentes: {list(df.columns)}"
        )
    return list(df.columns)


def _cell(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name not in row:
            continue
        val = row[name]
        if val is None:
            continue
        try:
            if pd.isna(val):
                continue
        except (TypeError, ValueError):
            pass
        if isinstance(val, str) and not val.strip():
            continue
        return val
    return None


def _as_float(val: Any, *, field: str, pf_name: str) -> float:
    try:
        return float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{pf_name}: '{field}' no numérico ({val!r})") from exc


def _rows(df: pd.DataFrame) -> list[dict[str, Any]]:
    return df.to_dict(orient="records")


# --------------------------------------------------------------------------- PF attribute helpers
def has_pf_attribute(obj: Any, name: str) -> bool:
    if obj is None or not name:
        return False
    has = getattr(obj, "HasAttribute", None)
    if callable(has):
        try:
            return bool(has(name))
        except Exception:
            pass
    try:
        getattr(obj, name)
        return True
    except Exception:
        return False


def set_pf_attribute(obj: Any, name: str, value: Any) -> tuple[bool, str]:
    """
    Intenta escribir y verificar. Retorna (ok, detalle).
    No marca éxito si la lectura posterior no coincide (tolerancia numérica).
    """
    if not has_pf_attribute(obj, name):
        return False, f"atributo '{name}' no existe en el objeto"

    wrote = False
    last_err = ""
    try:
        setattr(obj, name, value)
        wrote = True
    except Exception as exc:
        last_err = str(exc)
        setter = getattr(obj, "SetAttribute", None)
        if callable(setter):
            try:
                setter(name, value)
                wrote = True
            except Exception as exc2:
                last_err = str(exc2)

    if not wrote:
        return False, f"no se pudo escribir '{name}': {last_err}"

    # Verificar
    read_back = pf_attr(obj, name)
    if isinstance(value, (int, float)) and isinstance(read_back, (int, float)):
        if abs(float(read_back) - float(value)) > 1e-9 * max(1.0, abs(float(value))):
            return (
                False,
                f"escrito '{name}'={value} pero lectura={read_back}",
            )
    elif read_back is not None and value is not None and read_back != value:
        # strings / enums
        if str(read_back) != str(value):
            return False, f"escrito '{name}'={value!r} pero lectura={read_back!r}"
    return True, f"ok '{name}'={value}"


def write_first_available(
    obj: Any,
    candidates: Sequence[str],
    value: Any,
    *,
    dry_run: bool,
) -> tuple[str, str | None, str]:
    """
    Prueba candidatos en orden.
    Retorna (status, attr_usado|None, mensaje)
    status: written | skipped | failed
    """
    existing = [c for c in candidates if has_pf_attribute(obj, c)]
    if not existing:
        return (
            "skipped",
            None,
            f"ningún atributo candidato existe: {list(candidates)}",
        )
    if dry_run:
        return (
            "written",
            existing[0],
            f"dry-run: se escribiría {existing[0]}={value} "
            f"(candidatos disponibles: {existing})",
        )

    errors: list[str] = []
    for name in existing:
        ok, detail = set_pf_attribute(obj, name, value)
        if ok:
            unused = [c for c in existing if c != name]
            extra = f" (también existían: {unused})" if unused else ""
            return "written", name, detail + extra
        errors.append(detail)
    return "failed", None, "; ".join(errors)


# --------------------------------------------------------------------------- object resolve
def _full_name(obj: Any) -> str:
    try:
        if hasattr(obj, "GetFullName"):
            return str(obj.GetFullName())
    except Exception:
        pass
    return object_name(obj)


def build_object_index(
    app: Any, class_names: Iterable[str]
) -> dict[str, list[Any]]:
    """Índice loc_name.lower() → lista de objetos por clase solicitada."""
    index: dict[str, list[Any]] = {}
    for cls in class_names:
        try:
            objs = list(app.GetCalcRelevantObjects(cls) or [])
        except Exception:
            objs = []
        for obj in objs:
            key = object_name(obj).strip().lower()
            if not key:
                continue
            index.setdefault(f"{cls}::{key}", []).append(obj)
            index.setdefault(f"*::{key}", []).append(obj)
    return index


def resolve_object(
    app: Any,
    pf_name: str,
    pf_class: str | None,
    *,
    index: MutableMapping[str, list[Any]] | None = None,
) -> tuple[Any | None, str]:
    """
    Resuelve objeto por path completo o loc_name.
    Retorna (obj|None, mensaje).
    """
    name = str(pf_name).strip()
    if not name:
        return None, "pf_name vacío"

    cls = (pf_class or "").strip() or None

    # Path completo
    if "\\" in name or "/" in name or ".Elm" in name:
        # SearchObject + match por GetFullName en objetos relevantes
        classes = [cls] if cls else [
            "ElmLne",
            "ElmTr2",
            "ElmTr3",
            "ElmLod",
            "ElmCoup",
            "ElmSym",
            "ElmTerm",
        ]
        for c in classes:
            try:
                objs = list(app.GetCalcRelevantObjects(c) or [])
            except Exception:
                objs = []
            for obj in objs:
                full = _full_name(obj)
                if full == name or full.endswith(name) or name in full:
                    return obj, f"match path en {c}"
        # SearchObject si existe
        search = getattr(app, "SearchObject", None)
        if callable(search):
            try:
                found = search(name)
                if found is not None:
                    return found, "SearchObject"
            except Exception:
                pass
        return None, f"no encontrado por path: {name}"

    key = name.lower()
    if index is not None:
        bucket_keys = [f"{cls}::{key}"] if cls else [f"*::{key}"]
        if cls:
            bucket_keys.append(f"*::{key}")
        candidates: list[Any] = []
        for bk in bucket_keys:
            candidates.extend(index.get(bk, []))
        # dedupe by id
        uniq: list[Any] = []
        seen: set[int] = set()
        for o in candidates:
            oid = id(o)
            if oid not in seen:
                seen.add(oid)
                uniq.append(o)
        if len(uniq) == 1:
            return uniq[0], "match loc_name"
        if len(uniq) > 1:
            return None, f"loc_name ambiguo ({len(uniq)} objetos): {name}"
        return None, f"loc_name no encontrado: {name}"

    # Sin índice: búsqueda directa
    classes = [cls] if cls else ["ElmLod", "ElmLne", "ElmTr2", "ElmTr3"]
    hits: list[Any] = []
    for c in classes:
        try:
            objs = list(app.GetCalcRelevantObjects(c) or [])
        except Exception:
            objs = []
        for obj in objs:
            if object_name(obj).strip().lower() == key:
                hits.append(obj)
    if len(hits) == 1:
        return hits[0], "match loc_name"
    if len(hits) > 1:
        return None, f"loc_name ambiguo ({len(hits)} objetos): {name}"
    return None, f"loc_name no encontrado: {name}"


def _target_object(obj: Any, write_target: str | None) -> tuple[Any, str]:
    target = (write_target or "element").strip().lower()
    if target in {"element", "elm", ""}:
        return obj, "element"
    if target in {"type", "typ", "typ_id"}:
        typ = safe_attr(obj, "typ_id") or safe_attr(obj, "pType")
        if typ is None:
            raise ValueError("write_target=type pero typ_id/pType es None")
        return typ, "type"
    raise ValueError(f"write_target desconocido: {write_target!r}")


# --------------------------------------------------------------------------- importers
def import_reliability_assets(
    bridge: Any,
    path: str | Path,
    *,
    dry_run: bool,
    report: ImportReport,
) -> None:
    df = read_table(path)
    validate_columns(df, RELIABILITY_ASSETS_REQUIRED, label="reliability_assets")
    classes = sorted(
        {
            str(_cell(r, "pf_class")).strip()
            for r in _rows(df)
            if _cell(r, "pf_class") is not None
        }
    )
    index = build_object_index(bridge.app, classes or ["ElmLne", "ElmTr2", "ElmTr3"])
    n_ok = n_miss = 0

    for row in _rows(df):
        pf_name = str(_cell(row, "pf_name")).strip()
        pf_class = str(_cell(row, "pf_class")).strip()
        obj, how = resolve_object(bridge.app, pf_name, pf_class, index=index)
        if obj is None:
            n_miss += 1
            report.add(
                WriteAttempt(
                    "not_found",
                    pf_name,
                    pf_class,
                    message=how,
                    dry_run=dry_run,
                )
            )
            continue

        try:
            target, tgt_kind = _target_object(obj, _cell(row, "write_target"))
        except ValueError as exc:
            report.add(
                WriteAttempt(
                    "failed",
                    pf_name,
                    pf_class,
                    message=str(exc),
                    dry_run=dry_run,
                )
            )
            continue

        fields: list[tuple[str, Sequence[str], Any]] = []
        fr = _cell(row, "failure_rate")
        if fr is not None:
            fields.append(
                ("failure_rate", FAILURE_RATE_ATTRS, _as_float(fr, field="failure_rate", pf_name=pf_name))
            )
        mttr = _cell(row, "mttr_h", "outage_duration_h")
        if mttr is not None:
            fields.append(
                ("mttr_h", MTTR_ATTRS, _as_float(mttr, field="mttr_h", pf_name=pf_name))
            )
        una = _cell(row, "unavailability")
        if una is not None:
            fields.append(
                (
                    "unavailability",
                    UNAVAIL_ATTRS,
                    _as_float(una, field="unavailability", pf_name=pf_name),
                )
            )

        if not fields:
            report.add(
                WriteAttempt(
                    "skipped",
                    pf_name,
                    pf_class,
                    message="sin failure_rate/mttr/unavailability",
                    dry_run=dry_run,
                )
            )
            continue

        for field_name, candidates, value in fields:
            status, attr, msg = write_first_available(
                target, candidates, value, dry_run=dry_run
            )
            if status == "written":
                n_ok += 1
            report.add(
                WriteAttempt(
                    status,
                    pf_name,
                    pf_class,
                    field=field_name,
                    attr=attr,
                    value=value,
                    message=f"{msg} [target={tgt_kind}; resolve={how}]",
                    dry_run=dry_run,
                )
            )
            if status == "skipped":
                report.warnings.append(
                    f"{pf_name}.{field_name}: {msg}"
                )

    report.sections["reliability_assets"] = {
        "file": str(path),
        "rows": len(df),
        "resolved_writes": n_ok,
        "not_found_rows": n_miss,
    }


def import_reliability_load_points(
    bridge: Any,
    path: str | Path,
    *,
    dry_run: bool,
    report: ImportReport,
) -> None:
    df = read_table(path)
    validate_columns(df, RELIABILITY_LOADS_REQUIRED, label="reliability_load_points")
    index = build_object_index(bridge.app, ["ElmLod"])

    for row in _rows(df):
        pf_name = str(_cell(row, "pf_name")).strip()
        obj, how = resolve_object(bridge.app, pf_name, "ElmLod", index=index)
        if obj is None:
            report.add(
                WriteAttempt(
                    "not_found", pf_name, "ElmLod", message=how, dry_run=dry_run
                )
            )
            continue

        cust = _cell(row, "customers", "weight")
        prio = _cell(row, "priority")
        if cust is None and prio is None:
            report.add(
                WriteAttempt(
                    "skipped",
                    pf_name,
                    "ElmLod",
                    message="sin customers/weight/priority",
                    dry_run=dry_run,
                )
            )
            continue

        if cust is not None:
            value = _as_float(cust, field="customers", pf_name=pf_name)
            status, attr, msg = write_first_available(
                obj, CUSTOMERS_ATTRS, value, dry_run=dry_run
            )
            report.add(
                WriteAttempt(
                    status,
                    pf_name,
                    "ElmLod",
                    field="customers",
                    attr=attr,
                    value=value,
                    message=f"{msg} [resolve={how}]",
                    dry_run=dry_run,
                )
            )
            if status == "skipped":
                report.warnings.append(f"{pf_name}.customers: {msg}")

        if prio is not None:
            value = _as_float(prio, field="priority", pf_name=pf_name)
            status, attr, msg = write_first_available(
                obj, PRIORITY_ATTRS, value, dry_run=dry_run
            )
            report.add(
                WriteAttempt(
                    status,
                    pf_name,
                    "ElmLod",
                    field="priority",
                    attr=attr,
                    value=value,
                    message=f"{msg} [resolve={how}]",
                    dry_run=dry_run,
                )
            )
            if status == "skipped":
                report.warnings.append(f"{pf_name}.priority: {msg}")

    report.sections["reliability_load_points"] = {
        "file": str(path),
        "rows": len(df),
    }


def import_demand_loads(
    bridge: Any,
    path: str | Path,
    *,
    dry_run: bool,
    report: ImportReport,
    year_filter: str | None = None,
) -> None:
    df = read_table(path)
    validate_columns(df, DEMAND_LOADS_REQUIRED, label="demand_loads")
    index = build_object_index(bridge.app, ["ElmLod"])

    for row in _rows(df):
        pf_name = str(_cell(row, "pf_name")).strip()
        year = _cell(row, "year")
        if year_filter and year is not None and str(year).strip() != str(year_filter):
            report.add(
                WriteAttempt(
                    "skipped",
                    pf_name,
                    "ElmLod",
                    field="year",
                    value=year,
                    message=f"year={year} ≠ filtro {year_filter}",
                    dry_run=dry_run,
                )
            )
            continue

        obj, how = resolve_object(bridge.app, pf_name, "ElmLod", index=index)
        if obj is None:
            report.add(
                WriteAttempt(
                    "not_found", pf_name, "ElmLod", message=how, dry_run=dry_run
                )
            )
            continue

        writes: list[tuple[str, Sequence[str], Any]] = []
        p = _cell(row, "p_mw")
        if p is not None:
            writes.append(("p_mw", P_SET_ATTRS, _as_float(p, field="p_mw", pf_name=pf_name)))
        q = _cell(row, "q_mvar")
        if q is not None:
            writes.append(
                ("q_mvar", Q_SET_ATTRS, _as_float(q, field="q_mvar", pf_name=pf_name))
            )
        scale = _cell(row, "scale", "growth_factor")
        if scale is not None:
            writes.append(
                ("scale", SCALE_ATTRS, _as_float(scale, field="scale", pf_name=pf_name))
            )

        if not writes:
            report.add(
                WriteAttempt(
                    "skipped",
                    pf_name,
                    "ElmLod",
                    message="sin p_mw/q_mvar/scale",
                    dry_run=dry_run,
                )
            )
            continue

        for field_name, candidates, value in writes:
            status, attr, msg = write_first_available(
                obj, candidates, value, dry_run=dry_run
            )
            report.add(
                WriteAttempt(
                    status,
                    pf_name,
                    "ElmLod",
                    field=field_name,
                    attr=attr,
                    value=value,
                    message=f"{msg} [resolve={how}]",
                    dry_run=dry_run,
                )
            )
            if status == "skipped":
                report.warnings.append(f"{pf_name}.{field_name}: {msg}")

    report.sections["demand_loads"] = {"file": str(path), "rows": len(df)}


def import_demand_growth(
    bridge: Any,
    path: str | Path,
    *,
    dry_run: bool,
    report: ImportReport,
    year_filter: str | None = None,
) -> None:
    """
    Aplica growth_factor a ElmLod vía scale/pscale.
    No crea Operation Scenarios DigSILENT (limitación documentada).
    """
    df = read_table(path)
    validate_columns(df, DEMAND_GROWTH_REQUIRED, label="demand_growth")
    report.warnings.append(
        "demand_growth escribe scale en ElmLod; no edita Operation Scenarios PF."
    )

    try:
        loads = list(bridge.app.GetCalcRelevantObjects("ElmLod") or [])
    except Exception:
        loads = list(getattr(bridge.cache, "loads", []) or [])

    applied_rows = 0
    for row in _rows(df):
        year = str(_cell(row, "year")).strip()
        if year_filter and year != str(year_filter):
            continue
        factor = _cell(row, "growth_factor", "p_scale")
        q_factor = _cell(row, "q_scale")
        apply_to = str(_cell(row, "apply_to") or "all").strip()
        if factor is None and q_factor is None:
            report.add(
                WriteAttempt(
                    "skipped",
                    f"year={year}",
                    message="sin growth_factor/p_scale/q_scale",
                    dry_run=dry_run,
                )
            )
            continue

        factor_f = (
            _as_float(factor, field="growth_factor", pf_name=f"year={year}")
            if factor is not None
            else None
        )
        q_f = (
            _as_float(q_factor, field="q_scale", pf_name=f"year={year}")
            if q_factor is not None
            else None
        )

        matched = 0
        for load in loads:
            loc = object_name(load)
            if apply_to.lower() != "all" and apply_to.lower() not in loc.lower():
                continue
            matched += 1
            if factor_f is not None:
                status, attr, msg = write_first_available(
                    load, SCALE_ATTRS, factor_f, dry_run=dry_run
                )
                report.add(
                    WriteAttempt(
                        status,
                        loc,
                        "ElmLod",
                        field="growth_factor",
                        attr=attr,
                        value=factor_f,
                        message=f"{msg} [year={year}; apply_to={apply_to}]",
                        dry_run=dry_run,
                    )
                )
            if q_f is not None:
                status, attr, msg = write_first_available(
                    load, QSCALE_ATTRS, q_f, dry_run=dry_run
                )
                report.add(
                    WriteAttempt(
                        status,
                        loc,
                        "ElmLod",
                        field="q_scale",
                        attr=attr,
                        value=q_f,
                        message=f"{msg} [year={year}]",
                        dry_run=dry_run,
                    )
                )
        applied_rows += 1
        if matched == 0:
            report.warnings.append(
                f"demand_growth year={year}: ninguna ElmLod coincide apply_to={apply_to!r}"
            )

    report.sections["demand_growth"] = {
        "file": str(path),
        "rows": len(df),
        "rows_applied": applied_rows,
        "n_loads_in_case": len(loads),
        "limitation": "No escribe Operation Scenarios; solo scale en ElmLod.",
    }


def _create_load_on_bus(
    app: Any,
    *,
    name: str,
    bus: Any,
    p_mw: float,
    q_mvar: float,
    scale: float,
) -> tuple[Any | None, str]:
    """Intenta crear ElmLod en la barra indicada (API varía por versión PF)."""
    # 1) CreateObject sobre la barra
    create = getattr(bus, "CreateObject", None)
    if callable(create):
        try:
            lod = create("ElmLod", name)
            if lod is not None:
                return lod, "CreateObject en ElmTerm"
        except Exception as exc:
            last = str(exc)
        else:
            last = "CreateObject devolvió None"
    else:
        last = "ElmTerm sin CreateObject"

    # 2) CreateObject en el padre de la barra (carpeta de red)
    parent = None
    try:
        parent = bus.GetParent() if hasattr(bus, "GetParent") else None
    except Exception:
        parent = None
    if parent is not None:
        create_p = getattr(parent, "CreateObject", None)
        if callable(create_p):
            try:
                lod = create_p("ElmLod", name)
                if lod is not None:
                    # Intentar cablear bus1
                    for attr in ("bus1", "cterm", "bus1out"):
                        if has_pf_attribute(lod, attr):
                            try:
                                setattr(lod, attr, bus)
                                break
                            except Exception:
                                pass
                    return lod, "CreateObject en padre + enlace bus"
            except Exception as exc:
                last = str(exc)

    # 3) Carpeta netdata del proyecto
    get_folder = getattr(app, "GetProjectFolder", None)
    if callable(get_folder):
        for folder_key in ("netdata", "network", "equip"):
            try:
                folder = get_folder(folder_key)
            except Exception:
                folder = None
            if folder is None:
                continue
            create_f = getattr(folder, "CreateObject", None)
            if not callable(create_f):
                continue
            try:
                lod = create_f("ElmLod", name)
                if lod is not None:
                    for attr in ("bus1", "cterm"):
                        if has_pf_attribute(lod, attr):
                            try:
                                setattr(lod, attr, bus)
                                break
                            except Exception:
                                pass
                    return lod, f"CreateObject en GetProjectFolder({folder_key})"
            except Exception as exc:
                last = str(exc)

    return None, f"no se pudo crear ElmLod '{name}': {last}"


def import_connection_requests(
    bridge: Any,
    path: str | Path,
    *,
    dry_run: bool,
    report: ImportReport,
    year_filter: str | None = None,
) -> list[dict[str, Any]]:
    """
    Importa solicitudes de nueva carga (CSV/Excel) hacia DigSILENT.

    Columnas: name, p_mw, bus, year [, load_factor, q_mvar, pf_name, feeder, notes].
    - Si existe ElmLod con pf_name/name → actualiza P/Q/scale.
    - Si no existe → intenta crear ElmLod en el nodo `bus`.
    Potencia efectiva = p_mw × load_factor (default 1.0).
    """
    df = read_table(path)
    # Aceptar alias de columnas
    rename = {}
    aliases = {
        "name": ("name", "pf_name", "load_name", "solicitud"),
        "p_mw": ("p_mw", "potencia_mw", "potencia", "P_mw"),
        "bus": ("bus", "nodo", "bus_name", "ubicacion_nodo", "node"),
        "year": ("year", "anio", "año", "Year"),
        "load_factor": ("load_factor", "factor_carga", "fc", "loadfactor"),
        "q_mvar": ("q_mvar", "q_mvar", "reactivo"),
    }
    cols_lower = {c.lower(): c for c in df.columns}
    for canon, opts in aliases.items():
        if canon in df.columns:
            continue
        for opt in opts:
            if opt.lower() in cols_lower:
                rename[cols_lower[opt.lower()]] = canon
                break
    if rename:
        df = df.rename(columns=rename)

    validate_columns(df, CONNECTION_REQUESTS_REQUIRED, label="connection_requests")

    bus_index = build_object_index(bridge.app, ["ElmTerm"])
    load_index = build_object_index(bridge.app, ["ElmLod"])
    requests: list[dict[str, Any]] = []
    n_ok = n_miss = n_created = 0

    for row in _rows(df):
        name = str(_cell(row, "name", "pf_name")).strip()
        bus_name = str(_cell(row, "bus")).strip()
        year_raw = _cell(row, "year")
        year = str(int(float(year_raw))) if year_raw is not None else ""
        if year_filter and year and year_filter not in year:
            report.add(
                WriteAttempt(
                    "skipped",
                    name,
                    "ElmLod",
                    field="year",
                    value=year,
                    message=f"filtrado por year_filter={year_filter}",
                    dry_run=dry_run,
                )
            )
            continue

        p_nom = _as_float(_cell(row, "p_mw"), field="p_mw", pf_name=name)
        fc_raw = _cell(row, "load_factor", "factor_carga")
        load_factor = float(fc_raw) if fc_raw is not None else 1.0
        if load_factor <= 0:
            load_factor = 1.0
        p_eff = p_nom * load_factor
        q_raw = _cell(row, "q_mvar")
        if q_raw is not None:
            q_eff = _as_float(q_raw, field="q_mvar", pf_name=name)
        else:
            # cosφ≈0.9 → Q = P * tan(acos(0.9))
            q_eff = p_eff * 0.4843

        bus, bus_how = resolve_object(bridge.app, bus_name, "ElmTerm", index=bus_index)
        if bus is None:
            n_miss += 1
            report.add(
                WriteAttempt(
                    "not_found",
                    name,
                    "ElmTerm",
                    field="bus",
                    value=bus_name,
                    message=bus_how,
                    dry_run=dry_run,
                )
            )
            requests.append(
                {
                    "name": name,
                    "bus": bus_name,
                    "year": year,
                    "p_mw": p_nom,
                    "load_factor": load_factor,
                    "p_effective_mw": p_eff,
                    "q_mvar": q_eff,
                    "status": "bus_not_found",
                    "message": bus_how,
                }
            )
            continue

        load_name = str(_cell(row, "pf_name") or name).strip()
        lod, lod_how = resolve_object(bridge.app, load_name, "ElmLod", index=load_index)
        created = False
        if lod is None:
            if dry_run:
                report.add(
                    WriteAttempt(
                        "written",
                        load_name,
                        "ElmLod",
                        field="create",
                        value=bus_name,
                        message=f"dry-run: se crearía ElmLod en bus={bus_name} ({bus_how})",
                        dry_run=True,
                    )
                )
                created = True
                n_created += 1
            else:
                lod, create_how = _create_load_on_bus(
                    bridge.app,
                    name=load_name,
                    bus=bus,
                    p_mw=p_eff,
                    q_mvar=q_eff,
                    scale=1.0,
                )
                if lod is None:
                    report.add(
                        WriteAttempt(
                            "failed",
                            load_name,
                            "ElmLod",
                            field="create",
                            value=bus_name,
                            message=create_how,
                            dry_run=False,
                        )
                    )
                    requests.append(
                        {
                            "name": name,
                            "bus": bus_name,
                            "year": year,
                            "p_mw": p_nom,
                            "load_factor": load_factor,
                            "p_effective_mw": p_eff,
                            "q_mvar": q_eff,
                            "status": "create_failed",
                            "message": create_how,
                        }
                    )
                    continue
                created = True
                n_created += 1
                report.add(
                    WriteAttempt(
                        "written",
                        load_name,
                        "ElmLod",
                        field="create",
                        attr="ElmLod",
                        value=bus_name,
                        message=create_how,
                        dry_run=False,
                    )
                )
                # refrescar índice
                load_index.setdefault(f"ElmLod::{load_name.lower()}", []).append(lod)
                load_index.setdefault(f"*::{load_name.lower()}", []).append(lod)

        # Escribir P/Q/scale
        if lod is not None or dry_run:
            target = lod
            for field_name, value, candidates in (
                ("p_mw", p_eff, P_SET_ATTRS),
                ("q_mvar", q_eff, Q_SET_ATTRS),
                ("scale", 1.0, SCALE_ATTRS),
            ):
                if dry_run and target is None:
                    report.add(
                        WriteAttempt(
                            "written",
                            load_name,
                            "ElmLod",
                            field=field_name,
                            value=value,
                            message=f"dry-run: escribiría {field_name}={value}",
                            dry_run=True,
                        )
                    )
                    continue
                status, attr, msg = write_first_available(
                    target, candidates, value, dry_run=dry_run
                )
                report.add(
                    WriteAttempt(
                        status,
                        load_name,
                        "ElmLod",
                        field=field_name,
                        attr=attr,
                        value=value,
                        message=msg,
                        dry_run=dry_run,
                    )
                )
                if status == "written":
                    n_ok += 1

        requests.append(
            {
                "name": name,
                "pf_name": load_name,
                "bus": bus_name,
                "year": year,
                "p_mw": p_nom,
                "load_factor": load_factor,
                "p_effective_mw": p_eff,
                "q_mvar": q_eff,
                "feeder": str(_cell(row, "feeder") or "") or None,
                "notes": str(_cell(row, "notes") or "") or None,
                "status": "created" if created else "updated",
                "bus_resolve": bus_how,
            }
        )

    report.sections["connection_requests"] = {
        "n_rows": len(df),
        "n_written_fields": n_ok,
        "n_created": n_created,
        "n_bus_missing": n_miss,
        "requests": requests,
    }
    return requests


# --------------------------------------------------------------------------- orchestrator
def run_import(
    bridge: Any,
    *,
    reliability_assets: str | Path | None = None,
    reliability_loads: str | Path | None = None,
    demand: str | Path | None = None,
    demand_growth: str | Path | None = None,
    connection_requests: str | Path | None = None,
    dry_run: bool = True,
    year_filter: str | None = None,
    project_name: str | None = None,
    scenario_name: str | None = None,
) -> ImportReport:
    report = ImportReport(
        dry_run=dry_run,
        project=project_name,
        scenario=scenario_name,
    )
    if not any(
        [
            reliability_assets,
            reliability_loads,
            demand,
            demand_growth,
            connection_requests,
        ]
    ):
        raise ValueError(
            "Indique al menos un archivo: reliability_assets, reliability_loads, "
            "demand, demand_growth o connection_requests."
        )

    if reliability_assets:
        import_reliability_assets(
            bridge, reliability_assets, dry_run=dry_run, report=report
        )
    if reliability_loads:
        import_reliability_load_points(
            bridge, reliability_loads, dry_run=dry_run, report=report
        )
    if demand:
        import_demand_loads(
            bridge,
            demand,
            dry_run=dry_run,
            report=report,
            year_filter=year_filter,
        )
    if demand_growth:
        import_demand_growth(
            bridge,
            demand_growth,
            dry_run=dry_run,
            report=report,
            year_filter=year_filter,
        )
    if connection_requests:
        import_connection_requests(
            bridge,
            connection_requests,
            dry_run=dry_run,
            report=report,
            year_filter=year_filter,
        )

    # Refrescar caché tras escritura real
    if not dry_run and hasattr(bridge, "refresh_network_cache"):
        try:
            bridge.refresh_network_cache()
        except Exception as exc:
            report.warnings.append(f"refresh_network_cache: {exc}")

    return report


def save_report(report: ImportReport, path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    return out
