"""ENTSO-E Transparency Platform: every dataset, every country. Needs a free token."""

import io
import re
import zipfile
from datetime import UTC, datetime, timedelta
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from ..areas import EIC_TO_NAME, NEIGHBOURS, ZONES
from ..errors import UpstreamError
from ..models import FUELS, Result, SourceInfo, iso, parse_utc

INFO = SourceInfo(
    "entsoe", "ENTSO-E Transparency Platform", "https://transparency.entsoe.eu",
    "Only part of the data is CC BY 4.0. Check the platform's free re-use list before "
    "republishing: https://transparencyplatform.zendesk.com/hc/en-us/articles/"
    "40921911218961-Legal-Terms-and-Conditions",
    "Source: ENTSO-E Transparency Platform",
)
URL = "https://web-api.tp.entsoe.eu/api"
PAGE = 200
MAX_OFFSET = 4800
MAX_UNZIPPED = 200_000_000


def covers(dataset, area):
    return True


# --- XML helpers -----------------------------------------------------------

def _tree(body: bytes):
    try:
        root = fromstring(body)
    except (ParseError, DefusedXmlException):
        raise UpstreamError("ENTSO-E sent an answer that is not valid XML.") from None
    for el in root.iter():
        el.tag = el.tag.rsplit("}", 1)[-1]
    return root


def _documents(body: bytes) -> list:
    """Parse an answer (XML or ZIP of XML). An answer meaning "no data" gives []."""
    if body[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            files = [i for i in z.infolist() if i.filename.lower().endswith(".xml")]
            if sum(i.file_size for i in files) > MAX_UNZIPPED:
                raise UpstreamError("ENTSO-E sent an archive that is too large.")
            return [_tree(z.read(i)) for i in files]
    root = _tree(body)
    if root.tag.startswith("Acknowledgement"):
        text = " ".join(e.text or "" for e in root.iter("text")).strip()
        if "No matching data found" in text:
            return []
        raise UpstreamError(f"ENTSO-E refused the query: {text[:300]}")
    return [root]


def _step(t: datetime, resolution: str, n: int) -> datetime:
    m = re.fullmatch(r"PT(\d+)([MHS])", resolution)
    if m:
        unit = {"M": "minutes", "H": "hours", "S": "seconds"}[m[2]]
        return t + n * timedelta(**{unit: int(m[1])})
    m = re.fullmatch(r"P(\d+)([DWY])", resolution)
    if m and m[2] == "D":
        return t + timedelta(days=n * int(m[1]))
    if m and m[2] == "W":
        return t + timedelta(weeks=n * int(m[1]))
    if m:
        # Local New Year can fall on 31 December in UTC, so step from the next day.
        mid = t + timedelta(days=1)
        return mid.replace(year=mid.year + n * int(m[1])) - timedelta(days=1)
    raise UpstreamError(f"ENTSO-E used an unknown time resolution '{resolution[:20]}'.")


def points(series, field="quantity", period_tag="Period"):
    """Yield (start, end, value), filling the repeats that curve type A03 leaves out."""
    fill = series.findtext("curveType") == "A03"
    for period in series.iter(period_tag):
        t0 = parse_utc(period.findtext("timeInterval/start"))
        t_end = parse_utc(period.findtext("timeInterval/end"))
        res = period.findtext("resolution")
        known = {}
        for p in period.iter("Point"):
            text = p.findtext(field)
            if text not in (None, ""):
                known[int(p.findtext("position"))] = float(text.replace(",", ""))
        if not known:
            continue
        i, value = 1, None
        while (a := _step(t0, res, i - 1)) < t_end:
            value = known.get(i, value if fill else None)
            if value is not None:
                # Daily and longer steps can drift an hour across DST; the period end is exact.
                b = _step(t0, res, i)
                yield a, min(b, t_end), value
            i += 1
            if not fill and i > max(known):
                break


def _overlaps(a, b, start, end):
    return a < end and b > start


# --- parsers ---------------------------------------------------------------

def parse_series(docs, dataset, area_code, start, end) -> list[dict]:
    rows = {}
    for doc in docs:
        for ts in doc.iter("TimeSeries"):
            row = {"area": area_code}
            if dataset in ("generation", "capacity"):
                psr = ts.findtext("MktPSRType/psrType") or ""
                num = psr[1:]
                row["type"] = FUELS.get(int(num), "other") if num.isdigit() else "other"
            if dataset == "generation":
                # A series with an "out" zone is power taken from the grid, e.g. pumping.
                used = ts.find("outBiddingZone_Domain.mRID") is not None
                row["direction"] = "consumption" if used else "generation"
            field = "quantity"
            if dataset == "prices":
                field = "price.amount"
                pos = ts.findtext(
                    "classificationSequence_AttributeInstanceComponent.position")
                if pos not in (None, "1"):  # 2 and up are other auctions, not the coupled one
                    continue
                row["currency"] = ts.findtext("currency_Unit.name")
            for a, b, v in points(ts, field):
                if _overlaps(a, b, start, end):
                    r = {"start": iso(a), "end": iso(b), **row, "value": v}
                    # Finer steps win when hourly and quarter-hourly series overlap.
                    key = (r["start"], r.get("type"), r.get("direction"))
                    if key not in rows or r["end"] < rows[key]["end"]:
                        rows[key] = r
    return [rows[k] for k in sorted(rows, key=lambda k: tuple(x or "" for x in k))]


def parse_outages(docs, kind, start, end) -> list[dict]:
    latest = {}
    for doc in docs:
        mrid = doc.findtext("mRID")
        rev = int(doc.findtext("revisionNumber") or 1)
        if mrid not in latest or rev > latest[mrid][0]:
            latest[mrid] = (rev, doc)
    rows = []
    for mrid, (rev, doc) in latest.items():
        if doc.findtext("docStatus/value") in ("A09", "A13"):  # cancelled, withdrawn
            continue
        reason = " ".join(filter(None, (r.findtext("text") for r in doc.iter("Reason")))) or None
        published = doc.findtext("createdDateTime")
        for ts in doc.iter("TimeSeries"):
            pre = "production_RegisteredResource."
            nominal = ts.findtext(pre + "pSRType.powerSystemResources.nominalP")
            nominal = float(nominal) if nominal else None
            psr = (ts.findtext(pre + "pSRType.psrType") or "")[1:]
            base = {
                "kind": kind,
                "planned": {"A53": True, "A54": False}.get(ts.findtext("businessType")),
                "unit": ts.findtext(pre + "pSRType.powerSystemResources.name")
                or ts.findtext(pre + "name") or ts.findtext("Asset_RegisteredResource/name"),
                "unit_eic": ts.findtext(pre + "pSRType.powerSystemResources.mRID")
                or ts.findtext(pre + "mRID") or ts.findtext("Asset_RegisteredResource/mRID"),
                "fuel": FUELS.get(int(psr)) if psr.isdigit() and kind != "transmission" else None,
                "installed": nominal, "reason": reason,
                "published": iso(parse_utc(published)) if published else None,
                "id": mrid, "version": rev, "area": None,
            }
            if kind == "transmission":
                into, out = ts.findtext("in_Domain.mRID"), ts.findtext("out_Domain.mRID")
                base["from"], base["to"] = EIC_TO_NAME.get(out, out), EIC_TO_NAME.get(into, into)
            else:
                eic = ts.findtext("biddingZone_Domain.mRID")
                base["area"] = EIC_TO_NAME.get(eic, eic)
            for a, b, avail in _merged(ts):
                if _overlaps(a, b, start, end):
                    rows.append({
                        "start": iso(a), "end": iso(b), **base, "available": avail,
                        "value": round(nominal - avail, 3) if nominal is not None else None})
    return sorted(rows, key=lambda r: (r["start"], r["id"], r["unit"] or ""))


def _merged(ts):
    """Join neighbouring steps with the same available capacity.

    Outage points always hold until the next one, whatever the curve type says.
    """
    for period in ts.iter("Available_Period"):
        t0 = parse_utc(period.findtext("timeInterval/start"))
        t_end = parse_utc(period.findtext("timeInterval/end"))
        res = period.findtext("resolution")
        pts = sorted((int(p.findtext("position")), float(p.findtext("quantity")))
                     for p in period.iter("Point"))
        runs = []
        for pos, qty in pts:
            if not runs or runs[-1][1] != qty:
                runs.append((_step(t0, res, pos - 1), qty))
        for i, (a, qty) in enumerate(runs):
            yield a, runs[i + 1][0] if i + 1 < len(runs) else t_end, qty


# --- requests --------------------------------------------------------------

def _window(start, end):
    """ENTSO-E takes whole hours, so widen to the hour and trim afterwards."""
    lo = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    hi = end.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    if hi < end:
        hi += timedelta(hours=1)
    return {"periodStart": lo.strftime("%Y%m%d%H%M"), "periodEnd": hi.strftime("%Y%m%d%H%M")}


async def _query(http, token, start, end, ttl=300, **params):
    body = await http.get(
        "ENTSO-E", URL, {"securityToken": token, **_window(start, end), **params},
        ttl=ttl, allow=(400,))  # HTTP 400 carries the reason as XML
    return _documents(body)


async def _paged(http, token, start, end, warnings, **params):
    docs = []
    for offset in range(0, MAX_OFFSET + 1, PAGE):
        page = await _query(http, token, start, end, offset=offset, **params)
        docs += page
        if len(page) < PAGE:
            return docs
    warnings.append("ENTSO-E has more outages than it will return. Ask for a shorter period.")
    return docs


async def fetch(http, dataset, area, start, end, token=None, kinds=None, **_):
    warnings: list[str] = []

    async def q(**p):
        return await _query(http, token, start, end, **p)

    if dataset == "demand":
        docs = await q(documentType="A65", processType="A16", outBiddingZone_Domain=area.eic)
        return Result(parse_series(docs, dataset, area.code, start, end))
    if dataset == "generation":
        docs = await q(documentType="A75", processType="A16", in_Domain=area.eic)
        return Result(parse_series(docs, dataset, area.code, start, end))
    if dataset == "capacity":
        docs = await _query(
            http, token, datetime(start.year, 1, 1, tzinfo=UTC),
            datetime(end.year, 12, 31, tzinfo=UTC), ttl=86400,
            documentType="A68", processType="A33", in_Domain=area.eic)
        return Result(parse_series(docs, dataset, area.code, start, end))
    if dataset == "reservoirs":
        docs = await q(documentType="A72", processType="A16", in_Domain=area.eic)
        rows = parse_series(docs, dataset, area.code, start, end)
        return Result([{**r, "capacity": None, "fill_percent": None} for r in rows])
    if dataset == "prices":
        rows = []
        for z in area.zones:
            docs = await q(documentType="A44", in_Domain=ZONES[z], out_Domain=ZONES[z],
                           **{"contract_MarketAgreement.type": "A01"})
            found = parse_series(docs, dataset, z, start, end)
            other = {r["currency"] for r in found} - {"EUR", None}
            if other:
                warnings.append(f"{z} prices are in {', '.join(sorted(other))}, not EUR.")
            rows += found
        return Result(rows, warnings)
    if dataset == "flows":
        rows = []
        for z in area.zones:
            for n in sorted(NEIGHBOURS[z]):
                sides = {}
                for sign, src, dst in ((1, z, n), (-1, n, z)):
                    docs = await q(documentType="A11", in_Domain=ZONES[dst], out_Domain=ZONES[src])
                    for r in parse_series(docs, dataset, z, start, end):
                        sides.setdefault((r["start"], r["end"]), {})[sign] = r["value"]
                if any(len(v) == 1 for v in sides.values()):
                    warnings.append(f"{z}-{n}: some periods were published in one direction "
                                    "only; the other is taken as zero.")
                rows += [{"start": a, "end": b, "from": z, "to": n,
                          "value": round(v.get(1, 0) - v.get(-1, 0), 3)}
                         for (a, b), v in sorted(sides.items())]
        return Result(rows, warnings)

    # Outages
    rows = []
    kinds = kinds or ("generation", "production", "transmission")
    for kind, doc in (("generation", "A80"), ("production", "A77")):
        if kind in kinds:
            for z in area.zones:
                docs = await _paged(http, token, start, end, warnings, documentType=doc,
                                    BiddingZone_Domain=ZONES[z])
                rows += parse_outages(docs, kind, start, end)
    if "transmission" in kinds:
        for z in area.zones:
            for n in sorted(NEIGHBOURS[z]):
                for a, b in ((z, n), (n, z)):
                    docs = await _paged(http, token, start, end, warnings, documentType="A78",
                                        in_Domain=ZONES[b], out_Domain=ZONES[a])
                    rows += parse_outages(docs, "transmission", start, end)
    seen, unique = set(), []
    for r in sorted(rows, key=lambda r: (r["start"], r["id"])):
        key = tuple(r.items())
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return Result(unique, warnings)
