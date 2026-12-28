import json

import httpx
import pytest
from fastapi.testclient import TestClient

from eugrid import areas
from eugrid.app import app
from eugrid.http import Upstream

LOAD = b"""<GL_MarketDocument xmlns="urn:x"><TimeSeries><curveType>A01</curveType><Period>
<timeInterval><start>2026-01-01T00:00Z</start><end>2026-01-01T01:00Z</end></timeInterval>
<resolution>PT60M</resolution><Point><position>1</position><quantity>50000</quantity></Point>
</Period></TimeSeries></GL_MarketDocument>"""
DK = {"TimeUTC": "2026-01-01T00:00:00", "GrossCon": 1000.0, "ExchangeGermany": 25.0,
      "OnshoreWindPower": 10.0, "Biomass": 1.0, "Biogas": 2.0}
DAY = {"start": "2026-01-01", "end": "2026-01-02"}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.delenv("ENTSOE_TOKEN", raising=False)
    seen = []

    def handler(req):
        seen.append(req)
        if req.url.host == "web-api.tp.entsoe.eu":
            if req.url.params["securityToken"] == "bad":
                return httpx.Response(401)
            if req.url.params["securityToken"] == "down":
                return httpx.Response(503)
            return httpx.Response(200, content=LOAD)
        if req.url.host == "api.energidataservice.dk":
            recs = [{**DK, "PriceArea": z} for z in ("DK1", "DK2")]
            return httpx.Response(200, content=json.dumps({"records": recs}))
        return httpx.Response(429, headers={"Retry-After": "7"})

    app.state.http = Upstream(httpx.MockTransport(handler))
    with TestClient(app) as c:
        c.seen = seen
        yield c


def get(api, path, token=None, **params):
    headers = {"X-ENTSOE-Token": token} if token else {}
    return api.get(f"/v1/{path}", params=params, headers=headers)


def test_every_eu_member_is_listed(api):
    data = get(api, "areas", eu_only=True).json()["data"]
    assert len(data) == 27


def test_area_tables_are_consistent():
    for c in areas.COUNTRIES.values():
        assert all(z in areas.ZONES for z in c.zones)
    assert all(len(e) == 16 for e in [*areas.ZONES.values(), *areas.EXTRA_EIC])
    assert len(set(areas.ZONES.values())) == len(areas.ZONES)
    assert areas.resolve("el").code == "GR"


def test_token_unlocks_other_countries_and_never_leaks(api):
    r = get(api, "demand", area="MT", **DAY)
    assert r.status_code == 404 and "token" in r.json()["error"]["message"]
    r = get(api, "demand", token="good", area="fr", **DAY)
    assert r.json()["data"] == [{"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T01:00:00Z",
                                 "area": "FR", "value": 50000.0}]
    r = get(api, "demand", token="bad", area="FR", **DAY)
    assert r.status_code == 401 and "securityToken" not in r.text


def test_cache_is_shared_per_token_only(api):
    for token in ("a", "a", "b"):
        get(api, "demand", token=token, area="FR", **DAY)
    assert len(api.seen) == 2


def test_falls_back_when_entsoe_is_down(api):
    body = get(api, "demand", token="down", area="DK", **DAY).json()
    assert body["meta"]["source"]["id"] == "energinet"
    assert body["data"][0]["value"] == 2000.0
    assert body["meta"]["warnings"][0].startswith("Another source failed")


def test_danish_flows_and_generation(api):
    flow = get(api, "flows", area="DK1", **DAY).json()["data"]
    assert {(f["from"], f["to"], f["value"]) for f in flow} == {("DK1", "DE-LU", -25.0)}
    gen = get(api, "generation", area="DK1", **DAY).json()["data"]
    assert {g["type"]: g["value"] for g in gen} == {"biomass": 3.0, "wind_onshore": 10.0}
    assert len(api.seen) == 1


def test_csv(api):
    r = get(api, "demand", area="DK1", format="csv", **DAY)
    assert r.text.splitlines() == ["start,end,area,value",
                                   "2026-01-01T00:00:00Z,2026-01-01T01:00:00Z,DK1,1000.0"]


def test_rate_limit_is_passed_on(api):
    r = get(api, "reservoirs", area="NO", **DAY)
    assert r.status_code == 503 and r.headers["retry-after"] == "7"


@pytest.mark.parametrize("params", [
    {"start": "2026-01-02", "end": "2026-01-01"}, {"start": "2020-01-01", "end": "2026-01-01"},
    {"start": "yesterday"}, {"source": "nope"}])
def test_bad_input(api, params):
    assert get(api, "demand", area="DK", **params).status_code == 422
