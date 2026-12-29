import pytest

from tankerlog import ingest, store, update, visits

HOUR = 3600
KALUNDBORG = (55.667, 11.094)
AARHUS = (56.148, 10.224)
ANCHORAGE = (55.80, 10.77)
HEADER = "# Timestamp,Type of mobile,MMSI,..."


def leg(start, hours, at, sog=0.0, status="Moored", draught=8.0, destination="DKKAL"):
    """Fixes every five minutes at one spot."""
    return [
        {"ts": int(start * HOUR + s), "lat": at[0], "lon": at[1], "sog": sog, "status": status,
         "draught": draught, "destination": destination}
        for s in range(0, int(hours * HOUR), 300)
    ]  # fmt: skip


def voyage(hours, start, **kw):
    return leg(start, hours, (55.9, 10.9), sog=12.0, status="Under way using engine", **kw)


def log(track):
    return visits.visits(track, track[0]["ts"], track[-1]["ts"])


def row(time, mmsi="219000001", lat="55.667", lon="11.094", kind="Tanker", imo="9074729",
        name="TEST"):  # fmt: skip
    return (
        f"04/12/2026 {time},Class A,{mmsi},{lat},{lon},Moored,,0.0,,90,{imo},OABC,{name},{kind},,"
        "20,120,GPS,7.5,DKKAL,,AIS,,,,\n"
    )


def test_visit_has_ports_on_both_sides_and_skips_the_anchorage():
    track = (
        leg(0, 5, AARHUS) + voyage(4, 5) + leg(9, 6, ANCHORAGE, status="At anchor")
        + voyage(1, 15) + leg(16, 10, KALUNDBORG)
        + voyage(3, 26, draught=6.0, destination="NOMON")
    )  # fmt: skip
    first, second = log(track)
    assert (first["terminal"], first["arrival_seen"], first["went_to"]) == (
        "Aarhus", False, "Kalundborg",
    )  # fmt: skip
    assert (second["came_from"], second["came_from_kind"]) == ("Aarhus", "port")
    assert second["went_to_kind"] == "last_seen"
    assert second["reported_destination"] == "NOMON"
    assert second["cargo_guess"] == "probably unloaded"
    assert second["arrival"] == 16 * HOUR


def test_long_silence_at_sea_hides_the_previous_port():
    track = leg(0, 5, AARHUS) + voyage(1, 5) + voyage(1, 30) + leg(31, 8, KALUNDBORG)
    assert log(track)[-1]["came_from_kind"] == "left_coverage"


def test_silence_at_the_quay_is_one_visit():
    track = voyage(2, 0) + leg(2, 3, KALUNDBORG) + leg(25, 3, KALUNDBORG) + voyage(2, 28)
    assert len(log(track)) == 1


def test_moving_between_quays_is_one_visit():
    other = (55.6735, 11.096)
    track = voyage(2, 0) + leg(2, 3, KALUNDBORG) + voyage(1, 5) + leg(6, 3, other) + voyage(2, 9)
    (visit,) = log(track)
    assert (visit["arrival"], visit["departure"]) == (2 * HOUR, 9 * HOUR - 300)


def test_quay_is_recognised_when_the_crew_forgets_the_status():
    still = leg(0, 5, AARHUS, status="Under way using engine")
    swinging = [{**p, "lat": p["lat"] + 0.002 * (i % 3)} for i, p in enumerate(still)]
    assert visits.find_stops(still)[0].moored
    assert not visits.find_stops(swinging)[0].moored


def test_short_stops_and_ships_passing_are_ignored():
    assert log(voyage(2, 0) + leg(2, 0.5, KALUNDBORG) + voyage(2, 3)) == []


def test_parse_keeps_only_tankers_and_one_fix_per_five_minutes():
    lines = [HEADER, row("00:00:01"), row("00:00:11"), row("00:05:00"),
             row("00:00:02", mmsi="219000002", kind="Cargo"),
             row("00:10:00", lat="91.0", lon="0.0"), row("00:10:05", name='"A, B"')]  # fmt: skip
    ships, rows = ingest.parse(iter(lines))
    assert list(ships) == ["219000001"]
    assert ships["219000001"]["imo"] == 9074729
    assert [r[1] % 86400 for r in rows] == [1, 300, 605]


@pytest.mark.parametrize("text,ok", [("9074729", True), ("9074728", False), ("Unknown", False)])
def test_imo_checksum(text, ok):
    assert (ingest.valid_imo(text) is not None) == ok


def test_returning_ship_is_recognised_by_imo_after_changing_flag(tmp_path):
    db = store.connect(":memory:")
    for mmsi, start in ((1, 0), (2, 100)):
        db.execute(
            "INSERT INTO ships VALUES (?,?,9074729,'X',NULL,NULL,120,20)", (mmsi, str(start))
        )
        for p in voyage(2, start) + leg(start + 2, 5, KALUNDBORG) + voyage(2, start + 7):
            db.execute(
                "INSERT INTO positions VALUES (?,?,?,?,?,NULL,?,?,?)",
                (mmsi, p["ts"], p["lat"], p["lon"], p["sog"], p["status"], p["draught"],
                 p["destination"]),
            )  # fmt: skip
    rows = update.write(tmp_path, list(update.clean(visits.visit_log(db))))["all.csv"]
    assert [r["earlier_visits"] for r in rows] == ["0", "1"]


def test_measure_and_rank():
    np = pytest.importorskip("numpy")
    photos = pytest.importorskip("tankerlog.photos")
    infrared = np.full((120, 120), 100.0) + np.random.default_rng(0).normal(0, 5, (120, 120))
    infrared[59:61, 54:66] = 2000
    colour = np.full((3, 120, 120), 20)
    colour[0, 59:61, 54:66] = 150
    seen = photos.measure(infrared, colour)
    assert (seen["length"], seen["width"]) == (120, 20)
    known = {
        "red, same size": [{"length": 125, "width": 21, "colour": [140, 22, 21]}],
        "blue, same size": [{"length": 120, "width": 20, "colour": [20, 20, 150]}],
        "red, longer": [{"length": 250, "width": 44, "colour": [150, 20, 20]}],
    }
    assert photos.rank(seen, known)[0][1] == "red, same size"
    infrared[:60, :] = 2000  # land beside it
    assert photos.measure(infrared, colour) is None
