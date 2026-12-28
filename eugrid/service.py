"""Picks a source for each request; tries the next one if it fails or has no data."""

import os
from datetime import UTC, datetime

from . import areas
from .errors import BadRequest, NoSource, UpstreamError
from .models import DATASETS, iso
from .sources import elexon, energinet, energycharts, entsoe, nordpool, nve

# Order of preference. ENTSO-E goes first because its definitions match across countries.
SOURCES = {m.INFO.id: m for m in (entsoe, energinet, nve, nordpool, elexon, energycharts)}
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
    failures, answers = [], []
    for mod in mods:
        try:
            result = await mod.fetch(http, dataset, area, start, end, token=token, kinds=kinds)
        except UpstreamError as e:
            failures.append(e)
            continue
        answers.append((mod, result))
        if result.rows:
            break
    if not answers:
        raise failures[0]
    # The last answer has rows, or else none do and the preferred source speaks for all.
    mod, result = answers[-1] if answers[-1][1].rows else answers[0]
    rows = result.rows
    if dataset == "outages" and kinds:
        rows = [r for r in rows if r["kind"] in kinds]
    info = mod.INFO
    warnings = [f"Another source failed: {e}" for e in failures] + result.warnings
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
            "licence": result.licence,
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
