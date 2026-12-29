"""Read the Danish Maritime Authority's daily AIS files and keep thinned tanker positions.

A day is about 600 MB zipped and 16 million rows. Rows are streamed, never unpacked to disk.
"""

import csv
import io
import tempfile
import zipfile
from datetime import UTC, date, datetime

import httpx

from . import store

# The official site, http://aisdata.ais.dk, lists this bucket. The bucket also answers on https.
URL = "https://s3.eu-central-1.amazonaws.com/aisdata.ais.dk/aisdk-{day}.zip"
STEP = 300  # seconds between kept positions of one ship


def number(text):
    try:
        return float(text)
    except ValueError:
        return None


def valid_imo(text):
    """The last digit of an IMO number is a checksum, which catches most typing errors."""
    if len(text) != 7 or not text.isdigit():
        return None
    if sum(int(d) * w for d, w in zip(text, range(7, 1, -1))) % 10 != int(text[6]):
        return None
    return int(text)


def parse(lines):
    """Return ({mmsi: static facts}, [position rows]) for the tankers in one daily file."""
    rows, ships, last, tankers, slots = [], {}, {}, set(), {}
    next(lines)
    for line in lines:
        # Most rows repeat a ship within the same five minutes, so check that before parsing.
        stamp, kind, mmsi, _ = line.split(",", 3)
        if kind != "Class A":
            continue
        if stamp not in slots:
            moment = datetime.strptime(stamp, "%d/%m/%Y %H:%M:%S").replace(tzinfo=UTC)
            slots[stamp] = int(moment.timestamp())
        ts = slots[stamp]
        if ts // STEP == last.get(mmsi):
            continue
        r = next(csv.reader([line]))
        if len(r) != 26:
            continue
        lat, lon = number(r[3]), number(r[4])
        if lat is None or lon is None or not (50 < lat < 65 and -10 < lon < 30):
            continue
        last[mmsi] = ts // STEP
        if r[13] == "Tanker":
            tankers.add(mmsi)
            ship = ships.setdefault(mmsi, {})
            found = {
                "imo": valid_imo(r[10]),
                "name": r[12].strip(),
                "callsign": "" if r[11] == "Unknown" else r[11],
                "cargo": r[14],
                "length": number(r[16]),
                "width": number(r[15]),
            }
            for key, value in found.items():
                if value and key not in ship:
                    ship[key] = value
        destination = "" if r[19] == "Unknown" else r[19].strip()
        rows.append(
            (mmsi, ts, lat, lon, number(r[7]), number(r[9]), r[5], number(r[18]), destination)
        )
    return {m: ships[m] for m in tankers}, [r for r in rows if r[0] in tankers]


def download(day: date):
    """Fetch and read one day. Raises httpx.HTTPStatusError when it is not published."""
    with tempfile.TemporaryFile() as file:
        with httpx.stream("GET", URL.format(day=day), timeout=120) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes(1 << 20):
                file.write(chunk)
        with zipfile.ZipFile(file) as archive, archive.open(archive.namelist()[0]) as raw:
            return parse(io.TextIOWrapper(raw, "utf-8", errors="replace"))


def ingest(path, day: date):
    """Download one day and add it to a store. Days already stored are skipped."""
    db = store.connect(path)
    if db.execute("SELECT 1 FROM days WHERE day = ?", (str(day),)).fetchone():
        return
    ships, rows = download(day)
    with db:
        db.executemany("INSERT OR IGNORE INTO positions VALUES (?,?,?,?,?,?,?,?,?)", rows)
        db.executemany(
            "INSERT OR REPLACE INTO ships VALUES (?,?,?,?,?,?,?,?)",
            [
                (
                    m,
                    str(day),
                    *(s.get(k) for k in ("imo", "name", "callsign", "cargo", "length", "width")),
                )
                for m, s in ships.items()
            ],
        )
        db.execute("INSERT INTO days VALUES (?,?,?)", (str(day), len(rows), len(ships)))
    db.close()
