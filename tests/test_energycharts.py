"""Energy-Charts parsing, using the shape its v2 API returned on 2026-12-28."""

import json
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from eugrid import areas
from eugrid.app import app
from eugrid.http import Upstream
from eugrid.sources import energycharts as ec

T0, T1 = datetime(2026, 12, 27, tzinfo=UTC), datetime(2026, 12, 28, tzinfo=UTC)
FR = areas.resolve("FR")


def body(values, unit="MW", ts="2026-12-27T11:00:00+01:00", minutes=15):
    return {"unit": unit, "interval_minutes": minutes, "license": "CC BY 4.0",
            "series": [{"id": k} for k in values], "available_until": ts,
            "data": [{"timestamp": ts, "values": values}]}


def test_generation_and_demand():
    b = body({"nuclear": 46859.8, "battery_consumption": -7.6, "solar": None, "load": 54996.5,
              "residual_load": 1, "new_thing": 3})
    gen = ec.parse_power(b, "generation", FR, T0, T1)
    assert [(r["type"], r["direction"], r["value"]) for r in gen.rows] == [
        ("nuclear", "generation", 46859.8), ("battery", "consumption", 7.6)]
    assert gen.rows[0]["start"] == "2026-12-27T10:00:00Z"
    assert "new_thing" in gen.warnings[0] and "stops at" in gen.warnings[1]
    assert [r["value"] for r in ec.parse_power(b, "demand", FR, T0, T1).rows] == [54996.5]


def test_flows_are_mw_and_positive_when_leaving():
    r = ec.parse_flows(body({"spain": -2.606, "belgium": 2.206, "sum": 1}, "GW"), FR, T0, T1)
    assert {(x["to"], x["value"]) for x in r.rows} == {("ES", 2606.0), ("BE", -2206.0)}


def test_capacity_falls_back_to_latest_year():
    b = body({"nuclear": 62.99}, ts="2025-01-01T00:00:00+01:00", minutes=None)
    b["series"][0]["unit"] = "GW"
    b["unit"] = None
    r = ec.parse_capacity(b, FR, T0, T1)
    assert (r.rows[0]["start"][:4], r.rows[0]["value"]) == ("2025", 62990.0)
    assert "2025" in r.warnings[1]


@pytest.mark.parametrize("limited_after", [0, 2])
def test_price_zones_missing_after_rate_limit_are_named(monkeypatch, limited_after):
    monkeypatch.delenv("ENTSOE_TOKEN", raising=False)
    calls = []

    def handler(req):
        calls.append(req.url.params["bzn"])
        if len(calls) > limited_after:
            return httpx.Response(429)
        return httpx.Response(200, content=json.dumps(body({"day_ahead_price": 1.5}, "EUR / MWh")))

    app.state.http = Upstream(httpx.MockTransport(handler))
    with TestClient(app) as c:
        r = c.get("/v1/prices?area=SE&start=2026-12-27&end=2026-12-28")
    if not limited_after:
        assert r.status_code == 503
        return
    assert [d["area"] for d in r.json()["data"]] == ["SE1", "SE2"]
    assert "SE3, SE4" in r.json()["meta"]["warnings"][0]


def test_no_content_is_an_empty_answer_and_elexon_fills_gb(monkeypatch):
    monkeypatch.delenv("ENTSOE_TOKEN", raising=False)
    rec = {"startTime": "2026-12-27T00:00:00Z", "initialDemandOutturn": 22389}

    def handler(req):
        if req.url.host == "data.elexon.co.uk":
            return httpx.Response(200, content=json.dumps({"data": [rec]}))
        return httpx.Response(404, content=b"no content available")

    app.state.http = Upstream(httpx.MockTransport(handler))
    with TestClient(app) as c:
        q = "&start=2026-12-27&end=2026-12-28"
        me = c.get("/v1/generation?area=ME" + q)
        gb = c.get("/v1/demand?area=GB" + q).json()
    assert me.status_code == 200 and me.json()["data"] == []
    assert gb["meta"]["source"]["id"] == "elexon"
    assert [r["value"] for r in gb["data"]] == [22389]
