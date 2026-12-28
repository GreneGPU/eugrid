"""ENTSO-E parsing, checked against hand-written documents in the published layout."""

import io
import zipfile
from datetime import UTC, datetime

import pytest

from eugrid.errors import UpstreamError
from eugrid.sources import entsoe

T0, T1 = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)


def doc(series, root="GL_MarketDocument", head=""):
    xml = f'<?xml version="1.0"?><{root} xmlns="urn:x">{head}{series}</{root}>'
    return entsoe._documents(xml.encode())


def period(pts, res="PT60M", start="2026-01-01T00:00Z", end="2026-01-01T04:00Z",
           field="quantity", tag="Period"):
    body = "".join(f"<Point><position>{p}</position><{field}>{v}</{field}></Point>"
                   for p, v in pts)
    return (f"<{tag}><timeInterval><start>{start}</start><end>{end}</end></timeInterval>"
            f"<resolution>{res}</resolution>{body}</{tag}>")


def test_a03_repeats_are_filled_to_the_period_end():
    d = doc(f"<TimeSeries><curveType>A03</curveType>{period([(1, 5), (3, 7)])}</TimeSeries>")
    rows = entsoe.parse_series(d, "demand", "FR", T0, T1)
    assert [r["value"] for r in rows] == [5, 5, 7, 7]
    assert rows[-1]["end"] == "2026-01-01T04:00:00Z"


def test_a01_gaps_stay_gaps():
    d = doc(f"<TimeSeries><curveType>A01</curveType>{period([(1, 5), (3, 7)])}</TimeSeries>")
    rows = entsoe.parse_series(d, "demand", "FR", T0, T1)
    assert [r["start"][11:13] for r in rows] == ["00", "02"]


def test_generation_type_and_direction():
    def ts(zone):
        return (f"<TimeSeries><{zone}BiddingZone_Domain.mRID>x</{zone}BiddingZone_Domain.mRID>"
                f"<MktPSRType><psrType>B10</psrType></MktPSRType>"
                f"{period([(1, 9)], end='2026-01-01T01:00Z')}</TimeSeries>")
    rows = entsoe.parse_series(doc(ts("in") + ts("out")), "generation", "AT", T0, T1)
    assert [(r["type"], r["direction"]) for r in rows] == [
        ("hydro_pumped_storage", "consumption"), ("hydro_pumped_storage", "generation")]


def test_prices_keep_only_the_coupled_auction():
    def ts(pos, v):
        tag = "classificationSequence_AttributeInstanceComponent.position"
        p = period([(1, v)], end="2026-01-01T01:00Z", field="price.amount")
        return (f"<TimeSeries><{tag}>{pos}</{tag}><currency_Unit.name>EUR</currency_Unit.name>"
                f"{p}</TimeSeries>")
    rows = entsoe.parse_series(doc(ts(2, 99) + ts(1, -4.5)), "prices", "DE-LU", T0, T1)
    assert [r["value"] for r in rows] == [-4.5]


def test_yearly_step_with_local_new_year():
    p = period([(1, 100)], "P1Y", "2024-12-31T23:00Z", "2025-12-31T23:00Z")
    d = doc(f"<TimeSeries><MktPSRType><psrType>B16</psrType></MktPSRType>{p}</TimeSeries>")
    rows = entsoe.parse_series(d, "capacity", "DK", datetime(2025, 6, 1, tzinfo=UTC), T1)
    assert [(r["start"], r["end"], r["type"]) for r in rows] == [
        ("2024-12-31T23:00:00Z", "2025-12-31T23:00:00Z", "solar")]


def outage(rev=1, status="A05", pts=((1, 100), (61, 100), (121, 0))):
    pre = "production_RegisteredResource."
    p = period(pts, "PT1M", tag="Available_Period")
    return (
        '<Unavailability_MarketDocument xmlns="urn:y"><mRID>abc</mRID>'
        f"<revisionNumber>{rev}</revisionNumber>"
        "<createdDateTime>2025-12-31T10:00:00Z</createdDateTime>"
        f"<docStatus><value>{status}</value></docStatus>"
        "<TimeSeries><businessType>A54</businessType>"
        "<biddingZone_Domain.mRID>10YFR-RTE------C</biddingZone_Domain.mRID>"
        f"<{pre}pSRType.psrType>B14</{pre}pSRType.psrType>"
        f"<{pre}pSRType.powerSystemResources.name>UNIT 1</{pre}pSRType.powerSystemResources.name>"
        f"<{pre}pSRType.powerSystemResources.nominalP>900</{pre}pSRType.powerSystemResources.nominalP>"
        f"{p}</TimeSeries><Reason><code>B18</code><text>Failure</text></Reason>"
        "</Unavailability_MarketDocument>")


def zipped(*xml):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, x in enumerate(xml):
            z.writestr(f"{i}.xml", x)
    return entsoe._documents(buf.getvalue())


def test_outage_steps_are_merged_and_lost_capacity_computed():
    rows = entsoe.parse_outages(zipped(outage()), "generation", T0, T1)
    assert [(r["start"][11:16], r["end"][11:16], r["available"], r["value"]) for r in rows] == [
        ("00:00", "02:00", 100, 800), ("02:00", "04:00", 0, 900)]
    assert rows[0]["planned"] is False
    assert (rows[0]["fuel"], rows[0]["area"], rows[0]["reason"]) == ("nuclear", "FR", "Failure")


def test_latest_outage_revision_wins_and_withdrawn_is_dropped():
    docs = zipped(outage(1), outage(2, "A13"))
    assert entsoe.parse_outages(docs, "generation", T0, T1) == []


def ack(text):
    return (f'<Acknowledgement_MarketDocument xmlns="urn:z"><Reason><code>999</code>'
            f"<text>{text}</text></Reason></Acknowledgement_MarketDocument>").encode()


def test_acknowledgements():
    assert entsoe._documents(ack("No matching data found for Data item X")) == []
    with pytest.raises(UpstreamError, match="too many"):
        entsoe._documents(ack("too many"))


def test_entity_bombs_and_garbage_are_refused():
    bomb = b'<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>'
    for body in (bomb, b"<html"):
        with pytest.raises(UpstreamError):
            entsoe._documents(body)


def test_window_widens_to_whole_hours():
    w = entsoe._window(datetime(2026, 1, 1, 0, 30, tzinfo=UTC), datetime(2026, 1, 1, 2, 1, tzinfo=UTC))
    assert w == {"periodStart": "202601010000", "periodEnd": "202601010300"}
