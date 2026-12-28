import csv
import io
import os
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from . import __version__, areas, service
from .errors import BadRequest, GridError, UpstreamBusy
from .http import Upstream
from .models import DATASETS

MAX_SPAN = timedelta(days=366)
LIVE = timedelta(days=2)  # some countries publish more than a day late
Kind = Literal["generation", "production", "consumption", "transmission"]


@asynccontextmanager
async def lifespan(app):
    app.state.http = getattr(app.state, "http", None) or Upstream()
    yield
    await app.state.http.close()


app = FastAPI(
    title="eugrid", version=__version__, lifespan=lifespan,
    description="One simple API for European electricity grid data. Times are UTC. "
    "Every answer names its source and that source's terms.")


@app.exception_handler(GridError)
async def grid_error(_: Request, e: GridError):
    headers = {"Retry-After": str(e.retry_after)} if isinstance(e, UpstreamBusy) else None
    return JSONResponse({"error": {"code": e.code, "message": str(e)}}, e.status, headers)


def parse_time(text: str, name: str) -> datetime:
    try:
        if len(text) == 10:
            d = date.fromisoformat(text)
            return datetime(d.year, d.month, d.day, tzinfo=UTC)
        # An unescaped "+02:00" in a URL arrives as " 02:00".
        dt = datetime.fromisoformat(text.replace(" ", "+") if "T" in text else text)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except (ValueError, OverflowError):
        raise BadRequest(
            f"'{name}' must look like 2026-01-31 or 2026-01-31T12:00Z.") from None


class Common:
    def __init__(
        self,
        area: Annotated[str, Query(description="Country (DK) or bidding zone (DK1)")],
        start: Annotated[str | None, Query(description="UTC date or time, inclusive")] = None,
        end: Annotated[str | None, Query(description="UTC date or time, exclusive")] = None,
        format: Literal["json", "csv"] = "json",
        source: Annotated[str | None, Query(description="Force one source by id")] = None,
        x_entsoe_token: Annotated[str | None, Header(alias="X-ENTSOE-Token")] = None,
    ):
        self.area, self.format, self.source, self.token = area, format, source, x_entsoe_token
        self.start = parse_time(start, "start") if start else None
        self.end = parse_time(end, "end") if end else None

    def window(self, back=timedelta(days=1), ahead=timedelta(0)):
        now = datetime.now(UTC).replace(second=0, microsecond=0)
        if self.start and not self.end:
            end = max(now + ahead, self.start + back)
            end = min(end, self.start + MAX_SPAN)
        else:
            end = self.end or now + ahead
        start = self.start or (end - back - ahead)
        if start >= end:
            raise BadRequest("'start' must be before 'end'.")
        if end - start > MAX_SPAN:
            raise BadRequest("Ask for at most 366 days at a time.")
        return start, end


async def answer(request, dataset, c: Common, kinds=None, **window):
    start, end = c.window(**window)
    out = await service.query(request.app.state.http, dataset, c.area, start, end,
                              source=c.source, token=c.token, kinds=kinds)
    if c.format == "json":
        return out
    fields = list(dict.fromkeys(k for r in out["data"] for k in r))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields)
    w.writeheader()
    w.writerows({k: _safe(v) for k, v in r.items()} for r in out["data"])
    src = out["meta"]["source"]
    return Response(buf.getvalue(), media_type="text/csv", headers={
        "X-Source": src["name"].encode("ascii", "replace").decode(), "X-Source-Url": src["url"]})


def _safe(v):
    """Stop spreadsheet programs from running upstream free text as a formula."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v


Params = Annotated[Common, Depends()]


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/docs")


@app.get("/v1/areas", tags=["reference"])
async def list_areas(eu_only: bool = False):
    """All countries and the bidding zones inside them."""
    return {"data": [
        {"code": c.code, "name": c.name, "eu": c.eu, "zones": list(c.zones), "note": c.note or None}
        for c in sorted(areas.COUNTRIES.values(), key=lambda c: c.name) if c.eu or not eu_only]}


@app.get("/v1/coverage", tags=["reference"])
async def coverage(x_entsoe_token: Annotated[str | None, Header(alias="X-ENTSOE-Token")] = None):
    """Which datasets each country has, and which need an ENTSO-E token."""
    token = bool(x_entsoe_token or os.environ.get("ENTSOE_TOKEN"))
    return {"entsoe_token_set": token, "datasets": DATASETS, "data": service.coverage(token)}


@app.get("/v1/demand", tags=["data"])
async def demand(request: Request, c: Params):
    """Electricity demand in MW. Default: the last 48 hours."""
    return await answer(request, "demand", c, back=LIVE)


@app.get("/v1/generation", tags=["data"])
async def generation(request: Request, c: Params):
    """Generation by type in MW. `direction` is `consumption` for pumping and charging."""
    return await answer(request, "generation", c, back=LIVE)


@app.get("/v1/capacity", tags=["data"])
async def capacity(request: Request, c: Params):
    """Installed capacity by type in MW, per year."""
    return await answer(request, "capacity", c)


@app.get("/v1/prices", tags=["data"])
async def prices(request: Request, c: Params):
    """Day-ahead prices per bidding zone. Default: the last 24 hours and what is out for tomorrow."""
    return await answer(request, "prices", c, ahead=timedelta(days=2))


@app.get("/v1/flows", tags=["data"])
async def flows(request: Request, c: Params):
    """Physical flows in MW. Positive means power went `from` -> `to`."""
    return await answer(request, "flows", c, back=LIVE)


@app.get("/v1/reservoirs", tags=["data"])
async def reservoirs(request: Request, c: Params):
    """Weekly energy stored in hydro reservoirs, in MWh. Default: the last 8 weeks."""
    return await answer(request, "reservoirs", c, back=timedelta(weeks=8))


@app.get("/v1/outages", tags=["data"])
async def outages(request: Request, c: Params,
                  kind: Annotated[list[Kind] | None, Query()] = None):
    """Published plant and grid outages that overlap the period. `value` is the MW lost.

    Default: outages active now or starting within 24 hours. These are not customer power cuts.
    """
    return await answer(request, "outages", c, kinds=kind, back=timedelta(minutes=1),
                        ahead=timedelta(days=1))


def main():
    import uvicorn

    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"),
                port=int(os.environ.get("PORT", "8000")))
