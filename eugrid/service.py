"""Picks a source for each request and falls back to the next one if it fails."""

import os
from datetime import UTC, datetime

from . import areas
from .errors import BadRequest, NoSource, UpstreamError
from .models import DATASETS, iso
from .sources import energinet, entsoe, nordpool, nve

# Order of preference. ENTSO-E goes first because its definitions match across countries.
SOURCES = {m.INFO.id: m for m in (entsoe, energinet, nve, nordpool)}
NEEDS_TOKEN = {"entsoe"}


def candidates(dataset, area, token, only=None):
    out = []
    for sid, mod in SOURCES.items():
        if only and sid != only:
            continue
        if mod.covers(dataset, area) and (sid not in NEEDS_TOKEN or token):
            out.append(mod)
    return out


async def query(http, dataset, area_text, start, end, *, source=None, token=None, kinds=None):
    area = areas.resolve(area_text)
    token = token or os.environ.get("ENTSOE_TOKEN")
    if source and source not in SOURCES:
        raise BadRequest(f"Unknown source. Use one of: {', '.join(SOURCES)}.")
    mods = candidates(dataset, area, token, source)
    if not mods:
        if source and not SOURCES[source].covers(dataset, area):
            raise NoSource(f"{source} has no {dataset} data for {area.code}.")
        raise NoSource(
            f"{dataset} for {area.code} needs an ENTSO-E token. Set ENTSOE_TOKEN on the server "
            "or send an X-ENTSOE-Token header. The token is free: see the README.")
    failures = []
    for mod in mods:
        try:
            result = await mod.fetch(http, dataset, area, start, end, token=token, kinds=kinds)
            break
        except UpstreamError as e:
            failures.append(e)
    else:
        raise failures[0]
    rows = result.rows
    if dataset == "outages" and kinds:
        rows = [r for r in rows if r["kind"] in kinds]
    info = mod.INFO
    warnings = [f"Fell back to {info.name}: {e}" for e in failures] + result.warnings
    if not rows:
        warnings.append("The source has no data for this area and period.")
    note = areas.COUNTRIES[area.code].note if area.is_country else ""
    if note and (dataset == "prices" or not note.startswith("Prices")):
        warnings.append(note)
    return {
        "meta": {
            "dataset": dataset, "area": area.code, "unit": DATASETS[dataset]["unit"],
            "start": iso(start), "end": iso(end), "count": len(rows),
            "retrieved_at": iso(datetime.now(UTC)),
            "source": {"id": info.id, "name": info.name, "url": info.url,
                       "attribution": info.attribution, "terms": info.terms},
            "warnings": warnings,
        },
        "data": rows,
    }


def coverage(token_set: bool):
    out = []
    for c in areas.COUNTRIES.values():
        area = areas.resolve(c.code)
        out.append({
            "area": c.code, "name": c.name,
            "datasets": {
                d: {"sources": [m.INFO.id for m in SOURCES.values() if m.covers(d, area)],
                    "available_now": bool(candidates(d, area, token_set))}
                for d in DATASETS},
        })
    return out
