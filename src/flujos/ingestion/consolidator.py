"""Convierte un lote heterogéneo en un único contrato de entrada auditable."""

from __future__ import annotations

import csv
import json
import math
import re
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Iterable

import pandas as pd

SUPPORTED = {".csv", ".txt", ".xls", ".xlsx", ".json", ".geojson", ".xml", ".dgs", ".gpkg", ".zip"}
SYSTEM_COLUMNS = ("system_id", "sistema_id", "sistema", "network_id", "red_id", "project_id")
REVISION_COLUMNS = ("revision", "revisión", "rev", "version", "versión")
COMPANY_COLUMNS = ("company", "empresa", "utility", "concesionaria", "owner", "propietario")
COMPANY_TYPE_COLUMNS = ("company_type", "tipo_empresa", "utility_type", "actividad_empresa")
PLACE_COLUMNS = ("place", "lugar", "localidad", "distrito", "provincia", "departamento", "region")
EASTING_COLUMNS = ("easting", "utm_e", "este", "x_utm", "coord_x")
NORTHING_COLUMNS = ("northing", "utm_n", "norte", "y_utm", "coord_y")
EPSG_COLUMNS = ("epsg", "crs_epsg", "srid")
ZONE_COLUMNS = ("utm_zone", "zona_utm", "zone")
HEMISPHERE_COLUMNS = ("hemisphere", "hemisferio")
NULLS = {"", "nan", "none", "null", "nat"}


class ConsolidationError(ValueError):
    """El lote no puede convertirse sin riesgo de mezclar modelos."""


def load_unified_model(path: str | Path, *, require_ready: bool = True) -> dict[str, Any]:
    """Abre y verifica el único contrato admitido por módulos aguas abajo."""
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConsolidationError(f"Modelo unificado ilegible: {source}: {exc}") from exc
    if payload.get("schema") != "flujos.unified-electrical-model":
        raise ConsolidationError(
            "Contrato incorrecto: falta schema flujos.unified-electrical-model"
        )
    expected = payload.get("content_sha256")
    unsigned = dict(payload)
    unsigned.pop("content_sha256", None)
    actual = sha256(
        json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if not expected or expected != actual:
        raise ConsolidationError("El contenido del modelo fue alterado o está incompleto")
    if require_ready and not payload.get("ready_for_modules"):
        raise ConsolidationError(
            f"Modelo no apto para módulos: {payload.get('validation', {}).get('errors', [])}"
        )
    return payload


@dataclass(frozen=True)
class SourceRecord:
    path: str
    name: str
    extension: str
    family: str
    sha256: str
    size_bytes: int
    system_id: str | None
    revision: str | None
    datasets: tuple[str, ...]


def _hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _clean(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, str):
        value = value.strip()
        return None if value.lower() in NULLS else value
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _rows(frame: pd.DataFrame) -> list[dict[str, Any]]:
    frame = frame.copy()
    frame.columns = [str(column).strip() for column in frame.columns]
    return [
        {str(key): _clean(value) for key, value in row.items()} for row in frame.to_dict("records")
    ]


def _metadata_from_rows(rows: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    if not rows:
        return None, None
    columns = {str(key).strip().lower(): key for key in rows[0]}

    def unique(candidates: Iterable[str]) -> str | None:
        keys = [columns[name] for name in candidates if name in columns]
        values = {str(row[key]).strip() for key in keys for row in rows if row.get(key) is not None}
        if len(values) > 1:
            raise ConsolidationError(f"Metadato inconsistente dentro del archivo: {sorted(values)}")
        return next(iter(values), None)

    return unique(SYSTEM_COLUMNS), unique(REVISION_COLUMNS)


def _identity_from_datasets(
    datasets: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, Any], list[str]]:
    """Obtiene evidencia empresarial y espacial sin inventar una ubicación."""
    companies: set[str] = set()
    company_types: set[str] = set()
    places: set[str] = set()
    epsgs: set[int] = set()
    zones: set[int] = set()
    hemispheres: set[str] = set()
    points: list[tuple[float, float]] = []
    errors: list[str] = []

    def values(rows: list[dict[str, Any]], candidates: Iterable[str]) -> list[Any]:
        if not rows:
            return []
        columns = {str(key).strip().lower(): key for key in rows[0]}
        keys = [columns[name] for name in candidates if name in columns]
        return [row[key] for row in rows for key in keys if row.get(key) is not None]

    for name, rows in datasets.items():
        companies.update(str(value).strip() for value in values(rows, COMPANY_COLUMNS))
        company_types.update(
            str(value).strip().lower() for value in values(rows, COMPANY_TYPE_COLUMNS)
        )
        places.update(str(value).strip() for value in values(rows, PLACE_COLUMNS))
        for value in values(rows, EPSG_COLUMNS):
            try:
                epsgs.add(int(float(value)))
            except (TypeError, ValueError):
                errors.append(f"{name}: EPSG inválido {value!r}")
        for value in values(rows, ZONE_COLUMNS):
            try:
                zones.add(int(float(value)))
            except (TypeError, ValueError):
                errors.append(f"{name}: zona UTM inválida {value!r}")
        hemispheres.update(
            str(value).strip().upper()[0]
            for value in values(rows, HEMISPHERE_COLUMNS)
            if str(value).strip()
        )
        eastings = values(rows, EASTING_COLUMNS)
        northings = values(rows, NORTHING_COLUMNS)
        if bool(eastings) != bool(northings) or len(eastings) != len(northings):
            errors.append(f"{name}: coordenadas UTM incompletas o desalineadas")
            continue
        for easting, northing in zip(eastings, northings):
            try:
                point = (float(easting), float(northing))
            except (TypeError, ValueError):
                errors.append(f"{name}: coordenada UTM no numérica ({easting!r}, {northing!r})")
                continue
            if not 100_000 <= point[0] <= 900_000 or not 0 <= point[1] <= 10_000_000:
                errors.append(f"{name}: coordenada fuera del dominio UTM {point}")
            else:
                points.append(point)

    # EPSG 326xx/327xx codifica zona y hemisferio WGS84 UTM.
    for epsg in epsgs:
        if 32601 <= epsg <= 32660:
            zones.add(epsg - 32600)
            hemispheres.add("N")
        elif 32701 <= epsg <= 32760:
            zones.add(epsg - 32700)
            hemispheres.add("S")
        else:
            errors.append(f"EPSG {epsg} no identifica un CRS WGS84/UTM")
    if len(companies) > 1:
        errors.append(f"Se detectaron empresas distintas: {sorted(companies)}")
    if len(company_types) > 1:
        errors.append(f"Se detectaron tipos de empresa distintos: {sorted(company_types)}")
    if len(epsgs) > 1 or len(zones) > 1 or len(hemispheres) > 1:
        errors.append(
            f"CRS UTM inconsistente: epsg={sorted(epsgs)}, zonas={sorted(zones)}, hemisferios={sorted(hemispheres)}"
        )
    if points and (not zones or not hemispheres):
        errors.append("Hay coordenadas UTM pero falta zona/hemisferio o EPSG")

    bounds = None
    centroid = None
    if points:
        east = [point[0] for point in points]
        north = [point[1] for point in points]
        bounds = {
            "min_easting": min(east),
            "min_northing": min(north),
            "max_easting": max(east),
            "max_northing": max(north),
        }
        centroid = {"easting": sum(east) / len(east), "northing": sum(north) / len(north)}
        if math.hypot(max(east) - min(east), max(north) - min(north)) > 250_000:
            errors.append(
                "La extensión espacial supera 250 km; revise si los archivos pertenecen a la misma red"
            )

    identity = {
        "company": next(iter(companies), None),
        "company_type": next(iter(company_types), None),
        "places": sorted(places),
        "crs": {
            "epsg": next(iter(epsgs), None),
            "utm_zone": next(iter(zones), None),
            "hemisphere": next(iter(hemispheres), None),
        },
        "spatial": {
            "coordinate_system": "UTM",
            "point_count": len(points),
            "centroid": centroid,
            "bounds": bounds,
        },
    }
    return identity, errors


def _family(suffix: str) -> str:
    return {
        ".dgs": "powerfactory",
        ".geojson": "gis",
        ".gpkg": "gis",
        ".xls": "table",
        ".xlsx": "table",
        ".csv": "table",
        ".txt": "table",
        ".xml": "exchange",
        ".json": "exchange",
        ".zip": "package",
    }.get(suffix, "unknown")


def _read_xml(path: Path) -> list[dict[str, Any]]:
    root = ET.parse(path).getroot()
    children = list(root)
    rows: list[dict[str, Any]] = []
    for node in children:
        row = {str(key): _clean(value) for key, value in node.attrib.items()}
        row.update({child.tag.split("}")[-1]: _clean(child.text) for child in node})
        if row:
            row["_record_type"] = node.tag.split("}")[-1]
            rows.append(row)
    return rows


def _read_json(path: Path) -> dict[str, list[dict[str, Any]]]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if path.suffix.lower() == ".geojson" or (
        isinstance(payload, dict) and payload.get("type") == "FeatureCollection"
    ):
        rows = []
        for feature in payload.get("features", []):
            row = dict(feature.get("properties") or {})
            row["geometry"] = feature.get("geometry")
            rows.append(
                {key: _clean(value) if key != "geometry" else value for key, value in row.items()}
            )
        return {"features": rows}
    if isinstance(payload, list):
        return {
            "records": [item if isinstance(item, dict) else {"value": item} for item in payload]
        }
    if isinstance(payload, dict):
        tables: dict[str, list[dict[str, Any]]] = {}
        for key, value in payload.items():
            if isinstance(value, list):
                tables[str(key)] = [
                    item if isinstance(item, dict) else {"value": item} for item in value
                ]
        if tables:
            return tables
        return {"record": [payload]}
    raise ConsolidationError(f"JSON raíz no soportado: {path.name}")


def _read_gpkg(path: Path) -> dict[str, list[dict[str, Any]]]:
    excluded = {
        "gpkg_spatial_ref_sys",
        "gpkg_contents",
        "gpkg_geometry_columns",
        "gpkg_tile_matrix",
        "gpkg_tile_matrix_set",
        "sqlite_sequence",
    }
    tables: dict[str, list[dict[str, Any]]] = {}
    with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as connection:
        names = [
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        for name in names:
            if name in excluded or name.startswith("rtree_"):
                continue
            safe = name.replace('"', '""')
            frame = pd.read_sql_query(f'SELECT * FROM "{safe}"', connection)
            # Las geometrías binarias se conservan como hex para un JSON portable.
            for column in frame.columns:
                frame[column] = frame[column].map(
                    lambda value: value.hex() if isinstance(value, bytes) else value
                )
            tables[name] = _rows(frame)
    return tables


def _dgs_header(value: str) -> str:
    """Convierte ``FID(a:40)`` a ``FID`` conservando nombres de matrices."""
    return re.sub(r"\([^)]*\)$", "", value.strip())


def _read_dgs_ascii(path: Path) -> dict[str, list[dict[str, Any]]]:
    """Separa las tablas ``$$Class`` de un DGS ASCII de PowerFactory."""
    raw = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ConsolidationError(f"No se pudo decodificar el DGS: {path.name}")
    tables: dict[str, list[dict[str, Any]]] = {}
    table: str | None = None
    headers: list[str] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("*"):
            continue
        if stripped.startswith("$$"):
            values = next(csv.reader([stripped[2:]], delimiter=";", quotechar='"'))
            table = values[0].strip()
            headers = [_dgs_header(value) for value in values[1:]]
            if not table or not headers:
                raise ConsolidationError(f"DGS línea {line_number}: cabecera inválida")
            tables.setdefault(table, [])
            continue
        if table is None:
            continue
        values = next(csv.reader([stripped], delimiter=";", quotechar='"'))
        if len(values) > len(headers):
            raise ConsolidationError(
                f"DGS {table}, línea {line_number}: {len(values)} valores para {len(headers)} columnas"
            )
        values.extend([""] * (len(headers) - len(values)))
        row = {header: _clean(value.strip()) for header, value in zip(headers, values, strict=True)}
        # DGS estándar usa ID; se conserva FID como alias interno para admitir
        # también exportaciones antiguas de PowerFactory sin romper el modelo.
        if "ID" in row and "FID" not in row:
            row["FID"] = row["ID"]
        tables[table].append(row)
    if not tables:
        raise ConsolidationError(f"DGS sin secciones $$ utilizables: {path.name}")
    return tables


def _read_cyme_ascii(path: Path) -> dict[str, list[dict[str, Any]]]:
    """Lee el formato ASCII seccionado exportado por CYMDIST.

    Las filas ``FORMAT_*`` declaran las columnas de la sección que les sigue.
    Las secciones administrativas (por ejemplo ``[GENERAL]``) no son tablas de
    red y se omiten para que nunca puedan confundirse con cargas o líneas.
    """
    raw = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ConsolidationError(f"No se pudo decodificar el TXT de CYME: {path.name}")

    tables: dict[str, list[dict[str, Any]]] = {}
    section: str | None = None
    headers: list[str] = []
    headers_by_table: dict[str, list[str]] = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().replace(" ", "_").upper()
            headers = []
            continue
        if line.upper().startswith("FORMAT_") and "=" in line:
            declaration, values = line.split("=", 1)
            declared = declaration[7:].strip().replace(" ", "_").upper()
            # Algunos exportes repiten FORMAT_SECTION dentro de [SECTION].
            table = declared or section
            headers = [value.strip() for value in next(csv.reader([values]))]
            if not table or not headers or any(not header for header in headers):
                raise ConsolidationError(
                    f"TXT CYME línea {line_number}: declaración FORMAT inválida"
                )
            section = table
            headers_by_table[table] = headers
            tables.setdefault(table, [])
            continue
        if not headers or section is None:
            continue
        # CYMDIST puede intercalar ``FEEDER=...`` dentro de [SECTION] sin
        # repetir FORMAT_FEEDER. El prefijo selecciona la tabla declarada y no
        # forma parte del primer valor. Ignorarlo crea falsos tramos kilométricos.
        marker = re.match(r"^([A-Za-z][A-Za-z _-]*)=(.*)$", line)
        if marker:
            declared = marker.group(1).strip().replace(" ", "_").upper()
            if declared in headers_by_table:
                section = declared
                headers = headers_by_table[declared]
                line = marker.group(2)
        values = next(csv.reader([line]))
        if len(values) > len(headers):
            raise ConsolidationError(
                f"TXT CYME {section}, línea {line_number}: "
                f"{len(values)} valores para {len(headers)} columnas"
            )
        values.extend([""] * (len(headers) - len(values)))
        tables[section].append(
            {header: _clean(value) for header, value in zip(headers, values, strict=True)}
        )
    if not tables:
        raise ConsolidationError(f"TXT CYME sin secciones FORMAT utilizables: {path.name}")
    return tables


def _read_file(path: Path) -> dict[str, list[dict[str, Any]]]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return {path.stem: _rows(pd.read_csv(path, sep=None, engine="python"))}
    if suffix == ".txt":
        prefix = path.read_bytes()[:4096].decode("latin-1", errors="ignore")
        if re.search(r"(?im)^\s*\[GENERAL\]\s*$", prefix) and re.search(
            r"(?im)^\s*(?:CYMDIST_VERSION|FORMAT_[^=]+)=", prefix
        ):
            return _read_cyme_ascii(path)
        try:
            return {path.stem: _rows(pd.read_csv(path, sep=None, engine="python"))}
        except Exception:
            return {
                path.stem: [
                    {"line": line}
                    for line in path.read_text(encoding="utf-8-sig").splitlines()
                    if line.strip()
                ]
            }
    if suffix in {".xls", ".xlsx"}:
        return {
            str(name): _rows(frame) for name, frame in pd.read_excel(path, sheet_name=None).items()
        }
    if suffix in {".json", ".geojson"}:
        return _read_json(path)
    if suffix == ".xml":
        return {path.stem: _read_xml(path)}
    if suffix == ".dgs":
        # DGS ASCII suele ser delimitado; si el export es XML, se procesa como XML.
        if path.read_bytes()[:256].lstrip().startswith(b"<"):
            return {path.stem: _read_xml(path)}
        return _read_dgs_ascii(path)
    if suffix == ".gpkg":
        return _read_gpkg(path)
    raise ConsolidationError(f"No hay adaptador estructurado para {path.name}")


def _safe_zip_members(path: Path) -> list[zipfile.ZipInfo]:
    with zipfile.ZipFile(path) as archive:
        members = [item for item in archive.infolist() if not item.is_dir()]
        if len(members) > 1000 or sum(item.file_size for item in members) > 500 * 1024 * 1024:
            raise ConsolidationError(f"ZIP excede límites de seguridad: {path.name}")
        for item in members:
            member = Path(item.filename)
            if member.is_absolute() or ".." in member.parts:
                raise ConsolidationError(f"Ruta insegura dentro de ZIP: {item.filename}")
        return members


def _expand(paths: Iterable[Path]) -> tuple[list[Path], list[TemporaryDirectory[str]]]:
    expanded: list[Path] = []
    temporaries: list[TemporaryDirectory[str]] = []
    for path in paths:
        if path.suffix.lower() != ".zip":
            expanded.append(path)
            continue
        temp = TemporaryDirectory(prefix="flujos_ingest_")
        temporaries.append(temp)
        with zipfile.ZipFile(path) as archive:
            members = _safe_zip_members(path)
            archive.extractall(temp.name, members=members)
        expanded.extend(
            item
            for item in Path(temp.name).rglob("*")
            if item.is_file() and item.suffix.lower() in SUPPORTED - {".zip"}
        )
    return expanded, temporaries


def consolidate_inputs(
    inputs: Iterable[str | Path],
    output: str | Path,
    *,
    system_id: str | None = None,
    revision: str | None = None,
    strict: bool = True,
) -> dict[str, Any]:
    """Califica y consolida archivos; falla si mezcla sistema/revisión o hay fuentes inválidas."""
    original = [Path(item).resolve() for item in inputs]
    if not original:
        raise ConsolidationError("Debe indicar al menos un archivo")
    missing = [str(path) for path in original if not path.is_file()]
    unsupported = [path.name for path in original if path.suffix.lower() not in SUPPORTED]
    if missing or unsupported:
        raise ConsolidationError(
            f"Entradas inválidas; faltantes={missing}, no_soportadas={unsupported}"
        )

    expanded, temporaries = _expand(original)
    datasets: dict[str, list[dict[str, Any]]] = {}
    sources: list[SourceRecord] = []
    systems: set[str] = set()
    revisions: set[str] = set()
    errors: list[str] = []
    try:
        for path in expanded:
            try:
                tables = _read_file(path)
                metadata = [_metadata_from_rows(rows) for rows in tables.values() if rows]
                file_systems = {item[0] for item in metadata if item[0]}
                file_revisions = {item[1] for item in metadata if item[1]}
                if len(file_systems) > 1 or len(file_revisions) > 1:
                    raise ConsolidationError(
                        f"{path.name}: hojas/tablas de sistemas o revisiones diferentes"
                    )
                found_system = next(iter(file_systems), None)
                found_revision = next(iter(file_revisions), None)
                if found_system:
                    systems.add(found_system)
                if found_revision:
                    revisions.add(found_revision)
                keys = []
                for table, rows in tables.items():
                    key = f"{path.stem}::{table}"
                    datasets[key] = rows
                    keys.append(key)
                sources.append(
                    SourceRecord(
                        str(path),
                        path.name,
                        path.suffix.lower(),
                        _family(path.suffix.lower()),
                        _hash(path),
                        path.stat().st_size,
                        found_system,
                        found_revision,
                        tuple(keys),
                    )
                )
            except Exception as exc:
                errors.append(f"{path.name}: {exc}")
    finally:
        for temp in temporaries:
            temp.cleanup()

    if system_id:
        systems.add(system_id)
    if revision:
        revisions.add(revision)
    if len(systems) > 1:
        errors.append(f"Se detectaron sistemas distintos: {sorted(systems)}")
    if len(revisions) > 1:
        errors.append(f"Se detectaron revisiones distintas: {sorted(revisions)}")
    identity, identity_errors = _identity_from_datasets(datasets)
    errors.extend(identity_errors)
    if (
        not systems
        and identity["company"]
        and (identity["places"] or identity["spatial"]["point_count"])
    ):
        evidence = json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()
        slug = "-".join(str(identity["company"]).upper().split())[:32]
        systems.add(f"AUTO-{slug}-{sha256(evidence).hexdigest()[:12].upper()}")
    final_system = next(iter(systems), None)
    final_revision = next(iter(revisions), None)
    if not final_system:
        errors.append("No se pudo determinar system_id; declárelo en columnas o --system-id")
    if not final_revision:
        errors.append("No se pudo determinar revision; declárela en columnas o --revision")
    if strict and errors:
        raise ConsolidationError("; ".join(errors))

    payload: dict[str, Any] = {
        "schema": "flujos.unified-electrical-model",
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "system_id": final_system,
        "revision": final_revision,
        "identity": identity,
        "ready_for_modules": not errors,
        "validation": {
            "errors": errors,
            "source_count": len(sources),
            "dataset_count": len(datasets),
        },
        "sources": [asdict(source) for source in sources],
        "datasets": datasets,
    }
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    payload["content_sha256"] = sha256(canonical).hexdigest()
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
