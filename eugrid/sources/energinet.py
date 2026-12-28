"""Energinet's Energi Data Service: Denmark. No key needed."""

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from ..models import Result, SourceInfo, iso, parse_utc

INFO = SourceInfo(
    "energinet", "Energinet, Energi Data Service", "https://www.energidataservice.dk",
    "https://www.energidataservice.dk/Conditions_for_use_of_Danish_public_sector_data-"
    "License_for_use_of_data_in_ED.pdf", "Source: Energinet (energidataservice.dk)",
)
BASE = "https://api.energidataservice.dk/dataset/"
FUEL = {
    "OffshoreWindPower": "wind_offshore", "OnshoreWindPower": "wind_onshore",
    "HydroPower": "hydro_run_of_river", "SolarPower": "solar", "Biomass": "biomass",
    "Biogas": "biomass", "Waste": "waste", "FossilGas": "gas", "FossilOil": "oil",
    "FossilHardCoal": "hard_coal",
}
# Positive exchange values are imports to the Danish zone.
BORDER = {
    "ExchangeGermany": "DE-LU", "ExchangeNetherlands": "NL", "ExchangeGreatBritain": "GB",
    "ExchangeNorway": "NO2",
}
PRICE_SPLIT = datetime(2025, 9, 30, 22, tzinfo=UTC)  # hourly before, quarter-hourly after
HOUR = timedelta(hours=1)


def covers(dataset, area):
    return dataset in ("demand", "generation", "prices", "flows") and area.code in (
        "DK", "DK1", "DK2")


async def _get(http, name, start, end, zones, column="TimeUTC"):
    """Fetch whole UTC days for both Danish zones, then trim.

    Energinet allows few calls per dataset, so different queries must share a cached answer.
    """
    lo = start.astimezone(UTC).date()
    hi = (end.astimezone(UTC) - timedelta(microseconds=1)).date() + timedelta(days=1)
    params = {"start": f"{lo}T00:00", "end": f"{hi}T00:00", "timezone": "UTC",
              "filter": '{"PriceArea":["DK1","DK2"]}', "sort": f"{column} ASC", "limit": 0}
    records = json.loads(await http.get("Energinet", BASE + name, params))["records"]
    return [r for r in records
            if r["PriceArea"] in zones and start <= parse_utc(r[column]) < end]


def parse_balance(dataset, records, area) -> Result:
    wanted = set(area.zones)
    if dataset == "flows":
        rows = []
        for r in records:
            z = r["PriceArea"]
            t = parse_utc(r["TimeUTC"])
            borders = {**BORDER, "ExchangeSweden": "SE3" if z == "DK1" else "SE4",
                       "ExchangeGreatBelt": "DK2" if z == "DK1" else "DK1"}
            for col, other in borders.items():
                if r.get(col) is None or (z == "DK2" and other in ("NL", "GB", "NO2")):
                    continue
                rows.append({"start": iso(t), "end": iso(t + HOUR), "from": z, "to": other,
                             "value": round(-r[col], 3) + 0.0})
        return Result(rows)

    by_time = defaultdict(dict)
    for r in records:
        by_time[parse_utc(r["TimeUTC"])][r["PriceArea"]] = r
    rows, dropped = [], 0
    for t in sorted(by_time):
        zones = by_time[t]
        if set(zones) != wanted:  # a national total needs every zone
            dropped += 1
            continue
        base = {"start": iso(t), "end": iso(t + HOUR), "area": area.code}
        if dataset == "demand":
            vals = [z["GrossCon"] for z in zones.values()]
            if None in vals:
                dropped += 1
                continue
            rows.append({**base, "value": round(sum(vals), 3)})
        else:
            totals = {}
            for z in zones.values():
                for col, fuel in FUEL.items():
                    if z.get(col) is not None:
                        totals[fuel] = totals.get(fuel, 0) + z[col]
            rows += [{**base, "type": f, "direction": "generation", "value": round(v, 3)}
                     for f, v in sorted(totals.items())]
    warn = [f"{dropped} hours were left out because a zone was missing."] if dropped else []
    if dataset == "generation":
        warn.append("Solar excludes self-consumed production. Biogas is counted as biomass.")
    else:
        warn.append("Gross consumption, including transmission losses.")
    return Result(rows, warn)


async def fetch(http, dataset, area, start, end, **_):
    if dataset != "prices":
        recs = await _get(http, "GenerationProdTypeExchange", start, end, area.zones)
        return parse_balance(dataset, recs, area)
    rows = []
    for name, col, price, step, lo, hi in (
        ("Elspotprices", "HourUTC", "SpotPriceEUR", 60, start, min(end, PRICE_SPLIT)),
        ("DayAheadPrices", "TimeUTC", "DayAheadPriceEUR", 15, max(start, PRICE_SPLIT), end),
    ):
        if lo >= hi:
            continue
        for r in await _get(http, name, lo, hi, area.zones, col):
            t = parse_utc(r[col])
            if r[price] is not None:
                rows.append({"start": iso(t), "end": iso(t + timedelta(minutes=step)),
                             "area": r["PriceArea"], "value": round(r[price], 2)})
    return Result(rows)
