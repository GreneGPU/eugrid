"""Elexon Insights: demand in Great Britain. No key needed."""

import json
from datetime import timedelta

from ..models import Result, SourceInfo, iso, parse_utc

INFO = SourceInfo(
    "elexon", "Elexon Insights Solution", "https://bmrs.elexon.co.uk",
    "https://www.elexon.co.uk/disclaimer-and-reservation-of-rights/", "Source: Elexon",
)
URL = "https://data.elexon.co.uk/bmrs/api/v1/demand/outturn"
MAX_DAYS = 28


def covers(dataset, area):
    return dataset == "demand" and area.code == "GB"


async def fetch(http, dataset, area, start, end, **_):
    # Settlement days start at midnight in London, so ask for one extra day on each side.
    day, last = start.date() - timedelta(days=1), end.date() + timedelta(days=1)
    rows = {}
    while day <= last:
        stop = min(day + timedelta(days=MAX_DAYS - 1), last)
        body = json.loads(await http.get("Elexon", URL, {
            "settlementDateFrom": str(day), "settlementDateTo": str(stop), "format": "json"}))
        for r in body["data"]:
            t, value = parse_utc(r["startTime"]), r["initialDemandOutturn"]
            t_end = t + timedelta(minutes=30)
            if value is not None and t < end and t_end > start:
                rows[t] = {"start": iso(t), "end": iso(t_end), "area": area.code, "value": value}
        day = stop + timedelta(days=1)
    return Result([rows[t] for t in sorted(rows)],
                  ["National demand seen by the transmission grid (INDO)."])
