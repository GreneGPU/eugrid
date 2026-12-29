import gzip
import io
import json
import tarfile
from datetime import date

import pytest

pytest.importorskip("urllib3")
from jetlog import archive, mergers


def tar_day(monkeypatch, folders):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as t:
        for name in folders:
            for i in range(6):
                body = gzip.compress(json.dumps({"r": f"{name}{i}", "pad": "x" * 9}).encode())
                info = tarfile.TarInfo(f"./traces/{name}/trace_full_a{i}{name}.json")
                info.size = len(body)
                t.addfile(info, io.BytesIO(body))
    raw = buf.getvalue()
    cut = len(raw) // 2 + 100  # a split in the middle of an entry
    files = {"a": raw[:cut], "b": raw[cut:]}
    small = {"STEPS": (4096,), "PROBE": 2048, "NEAR": 3000, "CHUNK": 2048}
    for name, value in small.items():
        monkeypatch.setattr(archive, name, value)
    monkeypatch.setattr(archive, "_get", lambda u, a, b: (len(files[u]), files[u][a : b + 1]))
    return [(k, len(v)) for k, v in files.items()]


def test_finds_aircraft_in_unsorted_split_tar(monkeypatch, tmp_path):
    folders = [f"{(i * 37) % 256:02x}" for i in range(256)]
    files = tar_day(monkeypatch, folders)
    monkeypatch.setattr(archive, "parts", lambda day: files)
    got = archive.tracks(date(2024, 6, 6), ["a325", "a000", "a5ff", "a9ff"], tmp_path)
    assert {h: t["r"] for h, t in got.items()} == {"a325": "253", "a000": "000", "a5ff": "ff5"}


def test_damaged_day_is_an_error(monkeypatch, tmp_path):
    files = tar_day(monkeypatch, ["01", "02"])
    monkeypatch.setattr(archive, "parts", lambda day: files)
    with pytest.raises(ValueError, match="2 of 256"):
        archive.tracks(date(2024, 6, 6), ["a101"], tmp_path)


def test_landing_needs_low_altitude():
    over = [[0, 40.85, -74.06, 30000]]
    down = [[0, 40.85, -74.06, 900]]
    assert mergers.landed_near(over) == set()
    assert mergers.landed_near(down) == {"New York"}
    assert mergers.landed_near([[0, 39.57, -104.85, "ground"]]) == {"Denver", "Lakewood CO"}


def test_days_in_a_row_are_one_trip():
    assert mergers.trips({1, 2, 3, 9, 59, 61}, 1, 60) == 3


def test_jet_counts_only_while_the_buyer_owns_it():
    seen = lambda owner: {"a4bc9c": ["N404MM", owner, ["Fort Worth"]]}
    days = {
        date(2026, 6, 28): seen("MARTIN MARIETTA MATERIALS INC"),
        date(2026, 6, 1): seen("X LLC"),
    }
    got = mergers.series(days, "Martin Marietta", ["Fort Worth"], date(2026, 6, 29))
    assert got[0] == {1} and got[2] == {1, 28}


def test_at_least():
    assert mergers.at_least(1, [0.5, 0.5]) == pytest.approx(0.75)
