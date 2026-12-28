"""Nord Pool urgent market messages (UMM): outages, mostly northern Europe. No key needed."""

import json

from ..areas import EIC_TO_NAME, GERMAN_TSOS, ZONES
from ..models import FUELS, Result, SourceInfo, iso, parse_utc

INFO = SourceInfo(
    "nordpool", "Nord Pool REMIT UMM", "https://umm.nordpoolgroup.com",
    "Republishing may need Nord Pool's written consent: https://www.nordpoolgroup.com/49aff4/"
    "globalassets/download-center/remit/remit-umm-services-general-terms-19.11.2024.pdf",
    "Source: Nord Pool UMM",
)
URL = "https://ummapi.nordpoolgroup.com/messages"
PAGE = 2000
KINDS = (("generationUnits", "generation"), ("productionUnits", "production"),
         ("consumptionUnits", "consumption"), ("transmissionUnits", "transmission"))


def covers(dataset, area):
    return dataset == "outages"


def parse(messages, eics, start, end) -> list[dict]:
    rows = []
    for m in messages:
        if m["eventStatus"] != 1:
            continue
        for key, kind in KINDS:
            for u in m.get(key) or []:
                ends = {u.get("areaEic"), u.get("inAreaEic"), u.get("outAreaEic")}
                if not ends & eics:
                    continue
                for p in u.get("timePeriods") or []:
                    t0 = parse_utc(p["eventStart"])
                    t1 = parse_utc(p["eventStop"]) if p.get("eventStop") else None
                    if t0 >= end or (t1 and t1 <= start):
                        continue
                    row = {
                        "start": iso(t0), "end": iso(t1) if t1 else None, "kind": kind,
                        "planned": {1: False, 2: True}.get(m.get("unavailabilityType")),
                        "unit": u.get("name"), "unit_eic": u.get("eic"),
                        "fuel": FUELS.get(u.get("fuelType")),
                        "installed": u.get("installedCapacity"),
                        "available": p.get("availableCapacity"),
                        "value": p.get("unavailableCapacity"),
                        "reason": m.get("unavailabilityReason"),
                        "published": iso(parse_utc(m["publicationDate"])),
                        "id": m["messageId"], "version": m["version"],
                    }
                    if kind == "transmission":
                        row["area"] = None
                        row["from"] = _name(u.get("inAreaEic"), u.get("inAreaName"))
                        row["to"] = _name(u.get("outAreaEic"), u.get("outAreaName"))
                    else:
                        row["area"] = _name(u.get("areaEic"), u.get("areaName"))
                    rows.append(row)
    return sorted(rows, key=lambda r: (r["start"], r["id"], r["unit"] or ""))


def _name(eic, fallback):
    return EIC_TO_NAME.get(eic, fallback)


async def fetch(http, dataset, area, start, end, **_):
    eics = {area.eic} | {ZONES[z] for z in area.zones}
    if area.code in ("DE", "DE-LU"):
        eics |= set(GERMAN_TSOS)
    messages, total = [], 1
    while len(messages) < total:
        body = json.loads(await http.get("Nord Pool", URL, {
            "Areas": sorted(eics), "MessageTypes": [1, 2, 3], "Status": 1,
            "EventStartDate": iso(start), "EventStopDate": iso(end),
            "Limit": PAGE, "Skip": len(messages)}))
        total = body["total"]
        if not body["items"]:
            break
        messages += body["items"]
    return Result(parse(messages, eics, start, end), [
        "Only outages published through Nord Pool. An empty answer does not mean there are none."])
