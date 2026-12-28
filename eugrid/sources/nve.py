"""NVE: weekly Norwegian reservoir levels. No key needed."""

import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..models import Result, SourceInfo, iso

INFO = SourceInfo(
    "nve", "NVE (Norwegian Water Resources and Energy Directorate)",
    "https://www.nve.no/energi/analyser-og-statistikk/magasinstatistikk/",
    "Check NVE's terms before republishing.", "Source: NVE",
)
URL = "https://biapi.nve.no/magasinstatistikk/api/Magasinstatistikk/HentOffentligData"
OSLO = ZoneInfo("Europe/Oslo")


def covers(dataset, area):
    return dataset == "reservoirs" and (area.code == "NO" or area.code.startswith("NO"))


def parse(body: bytes, area, start, end) -> Result:
    kind, number = ("NO", 0) if area.is_country else ("EL", int(area.code[2:]))
    rows = []
    for r in json.loads(body):
        if r["omrType"] != kind or r["omrnr"] != number:
            continue
        monday = date.fromisocalendar(r["iso_aar"], r["iso_uke"], 1)
        t0 = datetime(monday.year, monday.month, monday.day, tzinfo=OSLO)
        t1 = t0 + timedelta(days=7)  # wall-clock week, so correct across DST changes
        if t1 <= start or t0 >= end:
            continue
        rows.append({
            "start": iso(t0), "end": iso(t1), "area": area.code,
            "value": round(r["fylling_TWh"] * 1e6, 1),
            "capacity": round(r["kapasitet_TWh"] * 1e6, 1),
            "fill_percent": round(r["fyllingsgrad"] * 100, 2),
        })
    return Result(sorted(rows, key=lambda x: x["start"]))


async def fetch(http, dataset, area, start, end, **_):
    return parse(await http.get("NVE", URL, ttl=3600), area, start, end)
