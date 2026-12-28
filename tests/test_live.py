"""Run with: pytest -m live"""

import os

import pytest
from fastapi.testclient import TestClient

from eugrid.app import app

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def api():
    app.state.http = None
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("path", [
    "demand?area=DK", "generation?area=DK1", "prices?area=DK2", "flows?area=DK1",
    "demand?area=FR", "reservoirs?area=NO", "reservoirs?area=NO2", "outages?area=NO", "outages?area=BE"])
def test_open_sources(api, path):
    r = api.get("/v1/" + path)
    assert r.status_code == 200, r.text
    assert r.json()["data"]


@pytest.mark.skipif(not os.environ.get("ENTSOE_TOKEN"), reason="needs ENTSOE_TOKEN")
@pytest.mark.parametrize("path", [
    "demand?area=FR", "generation?area=DE", "capacity?area=ES", "prices?area=IT", "flows?area=AT",
    "reservoirs?area=PT", "outages?area=FR&kind=generation"])
def test_entsoe(api, path):
    r = api.get("/v1/" + path, params={"source": "entsoe"} | dict(
        p.split("=") for p in path.split("?")[1].split("&")))
    assert r.status_code == 200, r.text
    assert r.json()["data"]
