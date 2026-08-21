"""Catálogos oficiales y resolución trazable de tipos de cable DGS."""

from __future__ import annotations

import csv
import hashlib
import re
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

OFFICIAL_MANUFACTURER_HOSTS = {
    "prysmian.com",
    "australia.prysmian.com",
    "asean.prysmian.com",
    "nz.prysmian.com",
    "nexans.com",
    "latrivenetacavi.nexans.com",
}

OFFICIAL_CATALOG_SOURCES = (
    {
        "manufacturer": "Prysmian",
        "voltage_class": "0.6/1 kV",
        "url": "https://australia.prysmian.com/sites/australia.prysmian.com/files/media/documents/prysmian_4ce_xlpe_circular_2022.pdf",
    },
    {
        "manufacturer": "Prysmian",
        "voltage_class": "6/10 kV",
        "url": "https://asean.prysmian.com/sites/asean.prysmian.com/files/media/documents/MV%20Cables%20-%20250219.pdf",
    },
    {
        "manufacturer": "Nexans",
        "voltage_class": "6/10(12) kV",
        "url": "https://latrivenetacavi.nexans.com/en/products/industrial-and-logistics/industrial-nocpr/RG16H1R12X38557.html",
    },
)


@dataclass(frozen=True)
class CableCatalogEntry:
    catalog_code: str
    manufacturer: str
    product_name: str
    voltage_kv: float
    section_mm2: float
    material: str
    cores: int
    installation: str
    r_ohm_per_km: float
    x_ohm_per_km: float
    max_current_ka: float
    source_url: str
    source_date: str
    source_sha256: str


def download_official_catalogs(output_dir: str | Path) -> list[dict[str, Any]]:
    """Descarga la lista blanca; no consulta sitios ni buscadores arbitrarios."""
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    results = []
    for source in OFFICIAL_CATALOG_SOURCES:
        url = str(source["url"])
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        if host not in OFFICIAL_MANUFACTURER_HOSTS:
            raise ValueError(f"Dominio de catálogo no autorizado: {host}")
        name = Path(urllib.parse.urlparse(url).path).name or f"{source['manufacturer']}.html"
        path = target / name
        request = urllib.request.Request(url, headers={"User-Agent": "flujos-catalog-audit/1.0"})
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
            content = response.read()
        path.write_bytes(content)
        results.append(
            {
                **source,
                "file": str(path),
                "sha256": hashlib.sha256(content).hexdigest(),
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
            }
        )
    return results


def load_catalog_csv(path: str | Path) -> tuple[CableCatalogEntry, ...]:
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    entries = []
    for row in rows:
        host = (urllib.parse.urlparse(row["source_url"]).hostname or "").lower()
        if host not in OFFICIAL_MANUFACTURER_HOSTS:
            raise ValueError(f"Fuente no oficial/no permitida: {host}")
        entries.append(
            CableCatalogEntry(
                catalog_code=row["catalog_code"],
                manufacturer=row["manufacturer"],
                product_name=row["product_name"],
                voltage_kv=float(row["voltage_kv"]),
                section_mm2=float(row["section_mm2"]),
                material=row["material"].lower(),
                cores=int(row["cores"]),
                installation=row["installation"].lower(),
                r_ohm_per_km=float(row["r_ohm_per_km"]),
                x_ohm_per_km=float(row["x_ohm_per_km"]),
                max_current_ka=float(row["max_current_ka"]),
                source_url=row["source_url"],
                source_date=row["source_date"],
                source_sha256=row["source_sha256"],
            )
        )
    return tuple(entries)


def detect_cable_attributes(*values: object) -> dict[str, Any]:
    text = " ".join(str(value or "") for value in values).lower()
    section_match = re.search(
        r"(?:x|\s)(35|50|70|95|120|150|185|240|300|400)(?:\s|/|mm|sm|$)", text
    )
    cores_match = re.search(r"\b([1-4])\s*x\s*(?:35|50|70|95|120|150|185|240|300|400)", text)
    return {
        "section_mm2": float(section_match.group(1)) if section_match else None,
        "cores": int(cores_match.group(1)) if cores_match else None,
        "material": "al"
        if re.search(r"\bal\b|alumin", text)
        else "cu"
        if re.search(r"\bcu\b|cobre|copper", text)
        else None,
        "installation": "overhead"
        if re.search(r"ohl|a[eé]re", text)
        else "underground"
        if re.search(r"cable|nayy|nkba|nyy|nAYcwy", text, re.I)
        else None,
    }


def match_catalog_entry(
    attributes: Mapping[str, Any], entries: Iterable[CableCatalogEntry]
) -> dict[str, Any]:
    required = ("voltage_kv", "section_mm2", "material", "cores", "installation")
    missing = [key for key in required if attributes.get(key) is None]
    if missing:
        return {"status": "unresolved", "missing": missing, "matches": []}
    matches = [
        entry
        for entry in entries
        if abs(entry.voltage_kv - float(attributes["voltage_kv"]))
        <= max(0.5, entry.voltage_kv * 0.1)
        and entry.section_mm2 == float(attributes["section_mm2"])
        and entry.material == str(attributes["material"]).lower()
        and entry.cores == int(attributes["cores"])
        and entry.installation == str(attributes["installation"]).lower()
    ]
    if len(matches) != 1:
        return {
            "status": "ambiguous" if matches else "unresolved",
            "missing": [],
            "matches": [asdict(item) for item in matches],
        }
    return {
        "status": "matched",
        "confidence": "exact",
        "entry": asdict(matches[0]),
        "matches": [asdict(matches[0])],
    }
