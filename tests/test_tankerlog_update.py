from datetime import date

from tankerlog import finland, update

BASE = dict.fromkeys(update.COLUMNS, "")
NAMES = {
    "FISKV": ("Skoldvik", "Finland"),
    "SEGOT": ("Goteborg", "Sweden"),
    "FIKTK": ("Kotka", "Finland"),
}


def row(arrival, departure="", terminal="Gothenburg", country="Sweden", imo="1", **kw):
    return {**BASE, "imo": imo, "terminal": terminal, "country": country,
            "arrival": arrival, "departure": departure, **kw}  # fmt: skip


def call(**kw):
    area = {"ata": "2026-12-04T10:00:00.000Z", "atd": "2026-12-05T10:00:00.000Z"}
    return {"portToVisit": "FISKV", "prevPort": "SEGOT", "nextPort": "FIKTK", "vesselName": "Test ",
            "imoLloyds": 9074729, "mmsi": 0, "vesselTypeCode": 81, "notLoading": True,
            "discharge": 1, "portAreaDetails": [area], **kw}  # fmt: skip


def test_finnish_call_becomes_a_visit():
    v = finland.visit(call(), NAMES)
    assert (v["terminal"], v["came_from"], v["went_to"]) == (
        "Skoldvik",
        "Goteborg, Sweden",
        "Kotka",
    )
    assert v["cargo_declared"] == "unloaded"
    assert finland.visit(call(notLoading=False, discharge=4), NAMES)["cargo_declared"] == "loaded"
    assert finland.visit(call(vesselTypeCode=50), NAMES) is None
    assert finland.visit(call(portToVisit="FIANK"), NAMES) is None
    waiting = finland.visit(call(portAreaDetails=[{"ata": "2026-12-04T10:00:00Z"}]), NAMES)
    assert (waiting["departure"], waiting["went_to_kind"]) == (None, "still_there")


def test_merge_keeps_old_visits_and_replaces_recent_ones():
    old = [row("2026-11-01T00:00Z", "2026-11-02T00:00Z"), row("2026-12-10T00:00Z", imo="2")]
    new = [row("2026-12-10T00:00Z", "2026-12-11T00:00Z", imo="2")]
    merged = update.merge(old, new, "2026-12-01T00:00Z")
    assert [(r["imo"], r["departure"]) for r in merged] == [
        ("1", "2026-11-02T00:00Z"), ("2", "2026-12-11T00:00Z"),
    ]  # fmt: skip


def test_merge_closes_a_long_visit_once():
    old = [row("2026-11-01T00:00Z", went_to_kind="still_there")]
    new = [row("", "2026-12-20T00:00Z", went_to="Malmö", went_to_kind="port")]
    (visit,) = update.merge(old, new, "2026-12-01T00:00Z")
    assert (visit["arrival"], visit["departure"]) == ("2026-11-01T00:00Z", "2026-12-20T00:00Z")
    assert visit["went_to"] == "Malmö"


def test_link_names_the_finnish_port_only_when_declared():
    def pair(declared):
        rows = [
            row("2026-12-01T00:00Z", "2026-12-02T00:00Z", went_to="Baltic Sea",
                went_to_kind="left_coverage"),
            row("2026-12-04T00:00Z", terminal="Skoldvik", country="Finland", came_from=declared),
        ]  # fmt: skip
        update.link(rows)
        return rows[0]["went_to"], rows[0]["went_to_kind"]

    assert pair("Goteborg, Sweden") == ("Skoldvik, Finland", "declared")
    assert pair("Tallinn, Estonia") == ("Baltic Sea", "left_coverage")


def test_update_twice_gives_the_same_files(tmp_path, monkeypatch):
    header = "# Timestamp,Type of mobile\n"

    def fix(minute, lat, sog, day):
        return (f"{day:02}/12/2026 {minute // 60:02}:{minute % 60:02}:00,Class A,219000001,{lat},"
                f"11.094,Moored,,{sog},,90,9074729,OABC,TEST,Tanker,,20,120,GPS,7.5,DKKAL,,AIS,,,,\n")  # fmt: skip

    def download(day):
        from tankerlog import ingest

        still = range(300, 900, 5) if day.day == 9 else []
        lines = [header] + [
            fix(m, "55.667" if m in still else "55.900", 0 if m in still else 12, day.day)
            for m in range(0, 1440, 5)
        ]
        return ingest.parse(iter(lines))

    monkeypatch.setattr(update, "ProcessPoolExecutor", Threads)
    monkeypatch.setattr(update.ingest, "download", download)
    monkeypatch.setattr(update.finland, "visits", lambda a, b: [finland.visit(call(), NAMES)])
    update.update(tmp_path, today=date(2026, 12, 12), max_days=5)
    first = {p.relative_to(tmp_path): p.read_text() for p in tmp_path.rglob("*.csv")}
    assert {str(p) for p in first} == {
        "all.csv", "countries/denmark.csv", "countries/finland.csv",
        "terminals/kalundborg.csv", "terminals/skoldvik.csv",
    }  # fmt: skip
    assert (
        "2026-12-09T05:00Z,2026-12-09T14:55Z"
        in first[next(p for p in first if p.stem == "denmark")]
    )
    update.update(tmp_path, today=date(2026, 12, 13), max_days=5)
    assert {p.relative_to(tmp_path): p.read_text() for p in tmp_path.rglob("*.csv")} == first


class Threads:
    """Runs jobs in this process, so that the test's replacements are seen."""

    def __init__(self, _):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    map = staticmethod(map)
