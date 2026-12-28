"""Energy-Charts (Fraunhofer ISE): most countries. No key, but few requests per minute."""

import json
from datetime import UTC, datetime, timedelta

from ..errors import UpstreamBusy
from ..models import Result, SourceInfo, iso, parse_utc

INFO = SourceInfo(
    "energycharts", "Energy-Charts (Fraunhofer ISE)", "https://www.energy-charts.info",
    "See the licence in meta.licence; it differs between datasets and price zones.",
    "Source: energy-charts.info",
)
BASE = "https://api.energy-charts.info/v2/"
NAME = "Energy-Charts"
# Its limit is about 2 requests a minute, so answers are kept longer than elsewhere.
TTL = 900

# Series id -> our type name
FUEL = {
    "biomass": "biomass", "fossil_brown_coal_lignite": "lignite",
    "fossil_coal_derived_gas": "coal_gas", "fossil_gas": "gas", "fossil_hard_coal": "hard_coal",
    "fossil_oil": "oil", "fossil_oil_shale": "oil_shale", "fossil_peat": "peat",
    "geothermal": "geothermal", "hydro_pumped_storage": "hydro_pumped_storage",
    "hydro_run_of_river": "hydro_run_of_river", "hydro_water_reservoir": "hydro_reservoir",
    "marine": "marine", "nuclear": "nuclear", "other_renewables": "other_renewable",
    "other_renewable": "other_renewable", "others": "other", "waste": "waste",
    "wind_offshore": "wind_offshore", "wind_onshore": "wind_onshore", "solar": "solar",
    "solar_ac": "solar", "battery": "battery",
}
SERIES = {k: (v, "generation") for k, v in FUEL.items()} | {
    "hydro_pumped_storage_consumption": ("hydro_pumped_storage", "consumption"),
    "battery_consumption": ("battery", "consumption"),
}
NOT_GENERATION = {
    "cross_border_electricity_trading", "load", "residual_load", "renewable_share_of_load",
    "renewable_share_of_generation",
}
COUNTRY_NAMES = {
    "albania": "AL", "austria": "AT", "belarus": "BY", "belgium": "BE",
    "bosnia_and_herzegovina": "BA", "bosnia_herzegovina": "BA", "bulgaria": "BG", "croatia": "HR",
    "cyprus": "CY", "czech_republic": "CZ", "czechia": "CZ", "denmark": "DK", "estonia": "EE",
    "finland": "FI", "france": "FR", "georgia": "GE", "germany": "DE", "greece": "GR",
    "hungary": "HU", "ireland": "IE", "italy": "IT", "kosovo": "XK", "latvia": "LV",
    "lithuania": "LT", "luxembourg": "LU", "malta": "MT", "moldova": "MD", "montenegro": "ME",
    "netherlands": "NL", "northern_ireland": "NI", "north_macedonia": "MK", "norway": "NO", "poland": "PL",
    "portugal": "PT", "romania": "RO", "russia": "RU", "serbia": "RS", "slovakia": "SK",
    "slovenia": "SI", "spain": "ES", "sweden": "SE", "switzerland": "CH", "turkey": "TR",
    "ukraine": "UA", "united_kingdom": "GB",
}
NO_COUNTRY = {"AL", "MT"}
ZONE_NAMES = {
    "IT-NORTH": "IT-North", "IT-CNORTH": "IT-Centre-North", "IT-CSOUTH": "IT-Centre-South",
    "IT-SOUTH": "IT-South", "IT-CALABRIA": "IT-Calabria", "IT-SICILY": "IT-Sicily",
    "IT-SARDINIA": "IT-Sardinia", "IE-SEM": "IE(SEM)", "UA": "UA-IPS",
}
# UA is left out because its prices are labelled EUR but are evidently in hryvnia.
NO_PRICE = {"UA", "AL", "BA", "CY", "GB", "MD", "MK", "MT", "XK"}


def covers(dataset, area):
    if dataset == "prices":
        return any(z not in NO_PRICE for z in area.zones)
    return (dataset in ("demand", "generation", "capacity", "flows")
            and area.is_country and area.code not in NO_COUNTRY)


async def _get(http, path, start=None, end=None, **params):
    if start:
        # Whole UTC days, so that similar queries share one cached answer.
        lo = start.astimezone(UTC).date()
        hi = (end.astimezone(UTC) - timedelta(microseconds=1)).date()
        params |= {"start": f"{lo}T00:00Z", "end": f"{hi}T23:59Z"}
    raw = await http.get(NAME, BASE + path, params, ttl=TTL, allow=(404,))
    if not raw.lstrip().startswith(b"{"):  # HTTP 404 "no content available"
        return {"series": [], "data": [], "unit": None, "interval_minutes": None}
    return json.loads(raw)


def _values(body, start, end):
    """Yield (start, end, series id, value), leaving out empty values."""
    step = timedelta(minutes=body["interval_minutes"] or 60)
    for rec in body["data"]:
        t = parse_utc(rec["timestamp"])
        if t < end and t + step > start:
            for sid, v in rec["values"].items():
                if v is not None:
                    yield iso(t), iso(t + step), sid, v


def _lag(body, end):
    """Say so when the source has not caught up with the period asked for."""
    until = body.get("available_until")
    if until and parse_utc(until) < min(end, datetime.now(UTC)) - timedelta(hours=3):
        return [f"The source's data currently stops at {iso(parse_utc(until))}."]
    return []


def _units(body):
    return {s["id"]: s.get("unit") or body["unit"] for s in body["series"]}


def _mw(value, unit):
    return round(value * {"GW": 1000, "MW": 1}[unit], 3) + 0.0


def parse_power(body, dataset, area, start, end) -> Result:
    units, rows, unknown = _units(body), [], set()
    for a, b, sid, v in _values(body, start, end):
        row = {"start": a, "end": b, "area": area.code}
        if dataset == "demand":
            if sid == "load":
                rows.append({**row, "value": _mw(v, units[sid])})
        elif sid in SERIES:
            kind, direction = SERIES[sid]
            value = _mw(v, units[sid])
            if direction == "consumption":  # published as negative numbers
                value = abs(value)
            rows.append({**row, "type": kind, "direction": direction, "value": value})
        elif sid not in NOT_GENERATION:
            unknown.add(sid)
    warnings = [f"Left out unrecognised series: {', '.join(sorted(unknown))}."] if unknown else []
    return Result(rows, warnings + _lag(body, end), body.get("license"))


def parse_flows(body, area, start, end) -> Result:
    units, rows, unknown = _units(body), [], set()
    for a, b, sid, v in _values(body, start, end):
        if sid == "sum":
            continue
        if sid not in COUNTRY_NAMES:
            unknown.add(sid)
            continue
        # Published with imports positive; here positive means from -> to.
        rows.append({"start": a, "end": b, "from": area.code, "to": COUNTRY_NAMES[sid],
                     "value": _mw(-v, units[sid])})
    warnings = [f"Left out unrecognised borders: {', '.join(sorted(unknown))}."] if unknown else []
    return Result(rows, warnings + _lag(body, end), body.get("license"))


def parse_capacity(body, area, start, end) -> Result:
    units = _units(body)
    years = {}
    for rec in body["data"]:
        if any(v is not None for v in rec["values"].values()):
            years[int(rec["timestamp"][:4])] = rec["values"]
    last = (end - timedelta(microseconds=1)).year
    wanted = [y for y in sorted(years) if start.year <= y <= last]
    warnings = ["Capacity at the end of each year."]
    if not wanted:
        earlier = [y for y in years if y < start.year]
        if earlier:
            wanted = [max(earlier)]
            warnings.append(f"Nothing for the period asked, so this is the latest year before "
                            f"it: {wanted[0]}.")
    rows = [
        {"start": iso(datetime(y, 1, 1, tzinfo=UTC)), "end": iso(datetime(y + 1, 1, 1, tzinfo=UTC)),
         "area": area.code, "type": FUEL[sid], "value": _mw(v, units[sid])}
        for y in wanted for sid, v in years[y].items() if sid in FUEL and v is not None]
    return Result(rows, warnings, body.get("license"))


async def fetch(http, dataset, area, start, end, **_):
    country = {"GB": "uk"}.get(area.code, area.code.lower())
    if dataset in ("demand", "generation"):
        body = await _get(http, "public_power", start, end, country=country)
        return parse_power(body, dataset, area, start, end)
    if dataset == "flows":
        return parse_flows(await _get(http, "cbpf", start, end, country=country), area, start, end)
    if dataset == "capacity":
        return parse_capacity(await _get(http, "installed_power", country=country),
                              area, start, end)
    rows, licences = [], set()
    zones = [z for z in area.zones if z not in NO_PRICE]
    for i, z in enumerate(zones):
        try:
            body = await _get(http, "price", start, end, bzn=ZONE_NAMES.get(z, z))
        except UpstreamBusy:
            if not rows:
                raise
            return Result(rows, [(f"Missing zones: {', '.join(zones[i:])}. {NAME} allows few "
                                 "requests per minute; ask again shortly.")],
                          "; ".join(sorted(licences)))
        licences.add(body.get("license") or "not stated")
        rows += [{"start": a, "end": b, "area": z, "value": v}
                 for a, b, _, v in _values(body, start, end)]
    return Result(rows, [], "; ".join(sorted(licences)))
