"""Keep a folder with the visit log up to date, and split it into CSV files by group.

    all.csv                        every visit
    countries/denmark.csv          one country
    terminals/kalundborg.csv       one terminal
    positions/2026-12-26.csv.gz    recent tanker positions, needed to work out the next update

Older positions are deleted, but finished visits stay in all.csv for good.
"""

import csv
import gzip
import re
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import httpx

from . import finland, ingest, store, visits
from .places import DECLARED_AS

LINK_DAYS = 14  # longest voyage joined up between a tracked terminal and Finland
KEEP_DAYS = 35  # days of positions kept
SETTLE_DAYS = 7  # the first days of the kept positions lack the voyage before, so trust the old log
FINLAND_DAYS = 30  # port calls are fetched again this far back, because agents correct them

COLUMNS = [
    "country", "terminal", "imo", "name", "mmsi", "length", "width", "arrival", "departure",
    "came_from", "came_from_kind", "went_to", "went_to_kind", "reported_destination",
    "draught_arrival", "draught_departure", "cargo_declared", "cargo_guess", "earlier_visits",
    "source",
]  # fmt: skip
DANISH = "Danish Maritime Authority ship positions"
SHIP = ["mmsi", "imo", "name", "callsign", "cargo", "length", "width"]
POSITION = ["mmsi", "ts", "lat", "lon", "sog", "heading", "status", "draught", "destination"]


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%MZ") if ts else None


def slug(name):
    name = name.replace("æ", "ae").replace("Æ", "Ae").replace("ø", "o").replace("Ø", "O")
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def clean(rows):
    """Readable times, and blanks where a visit runs past the data. All values become text."""
    for v in rows:
        v = {"source": DANISH, **v}
        if not v.pop("arrival_seen", True):
            v.update(arrival=None, came_from=None, came_from_kind="already_there")
        if not v.pop("departure_seen", True):
            v.update(departure=None, went_to=None, went_to_kind="still_there")
        v.update(arrival=iso(v["arrival"]), departure=iso(v["departure"]))
        yield {c: "" if v.get(c) is None else str(v[c]) for c in COLUMNS}


def ship_id(row):
    return row["imo"] or f"mmsi {row['mmsi']}"


def merge(old, new, since):
    """Replace visits that began after `since` (ISO time) with newly worked out ones.

    Visits from before are kept, but an unfinished one is closed when the new rows show its end.
    """
    kept = [dict(r) for r in old if (r["arrival"] or r["departure"]) < since]
    fresh = [r for r in new if (r["arrival"] or r["departure"]) >= since or not old]
    ends = {(ship_id(r), r["terminal"]): r for r in reversed(new) if r["departure"]}
    for row in kept:
        end = ends.get((ship_id(row), row["terminal"]))
        if not row["departure"] and end and end["departure"] > row["arrival"]:
            if end["arrival"] and end["arrival"] > row["arrival"]:
                continue  # a later visit; the end of this one was not seen
            for column in ("departure", "went_to", "went_to_kind", "reported_destination",
                           "draught_departure", "cargo_declared", "cargo_guess"):  # fmt: skip
                row[column] = end[column]
    # A visit that was already under way when the kept positions begin has no arrival time in the
    # new rows. The old log has the full visit, so drop the copy.
    known = {(ship_id(r), r["terminal"], r["departure"]) for r in kept}
    fresh = [r for r in fresh if (ship_id(r), r["terminal"], r["departure"]) not in known]
    return kept + fresh


def link(rows):
    """Name the Finnish port before or after a tracked visit, where the ship declared it.

    Trackers lose ships in the Baltic, but Finland records which port each one came from and
    went to. Rows are only joined when that declaration names the tracked terminal.
    """
    ships = {}
    for row in sorted(rows, key=lambda r: r["arrival"] or r["departure"]):
        ships.setdefault(ship_id(row), []).append(row)
    for calls in ships.values():
        for a, b in pairwise(calls):
            if (a["country"] == "Finland") == (b["country"] == "Finland"):
                continue
            if not a["departure"] or not b["arrival"]:
                continue
            gap = datetime.fromisoformat(b["arrival"]) - datetime.fromisoformat(a["departure"])
            if not timedelta(0) <= gap <= timedelta(LINK_DAYS):
                continue
            finnish, tracked = (a, b) if a["country"] == "Finland" else (b, a)
            side, declared = (
                ("came_from", a["went_to"]) if finnish is a else ("went_to", b["came_from"])
            )
            names = DECLARED_AS.get(tracked["terminal"], (tracked["terminal"],))
            if tracked[f"{side}_kind"] != "port" and slug(declared) in {
                slug(f"{n} {tracked['country']}") for n in names
            }:
                tracked[side] = f"{finnish['terminal']}, Finland"
                tracked[f"{side}_kind"] = "declared"


def write(folder, rows):
    """Write all.csv and one file for each country and terminal."""
    rows = sorted(rows, key=lambda r: (r["arrival"] or r["departure"], r["terminal"], ship_id(r)))
    seen, groups = {}, {"all.csv": rows}
    for row in rows:
        key = ship_id(row), row["terminal"]
        row["earlier_visits"] = str(seen.get(key, 0))
        seen[key] = seen.get(key, 0) + 1
        groups.setdefault(f"countries/{slug(row['country'])}.csv", []).append(row)
        groups.setdefault(f"terminals/{slug(row['terminal'])}.csv", []).append(row)
    for name, members in groups.items():
        path = Path(folder, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as file:
            table = csv.DictWriter(file, COLUMNS, lineterminator="\n")
            table.writeheader()
            table.writerows(members)
    return groups


def read(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def fetch_day(folder, day):
    """Save one day of tanker positions. Returns False when it is not published yet."""
    path = Path(folder, "positions", f"{day}.csv.gz")
    if path.exists():
        return True
    try:
        ships, rows = ingest.download(day)
    except httpx.HTTPStatusError as error:
        if error.response.status_code in (403, 404):
            return False
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    with gzip.open(part, "wt", newline="", encoding="utf-8") as file:
        out = csv.writer(file)
        out.writerow([len(ships)])
        out.writerows([mmsi, *(s.get(k) for k in SHIP[1:])] for mmsi, s in ships.items())
        out.writerows(rows)
    part.rename(path)  # a half-written day must not look finished
    return True


def load(folder):
    """The saved positions as a store in memory."""
    db = store.connect(":memory:")
    for path in sorted(Path(folder, "positions").glob("*.csv.gz")):
        day = path.name[:10]
        with gzip.open(path, "rt", newline="", encoding="utf-8") as file:
            table = csv.reader(file)
            count = int(next(table)[0])
            blank = [[v or None for v in next(table)] for _ in range(count)]
            db.executemany(
                "INSERT INTO ships VALUES (?,?,?,?,?,?,?,?)", [(r[0], day, *r[1:]) for r in blank]
            )
            db.executemany(
                "INSERT OR IGNORE INTO positions VALUES (?,?,?,?,?,?,?,?,?)",
                ([v or None for v in r[:8]] + [r[8]] for r in table),
            )
    return db


def update(folder, today=None, max_days=KEEP_DAYS, workers=2):
    """Fetch what is new and rewrite the log. Safe to run as often as you like."""
    folder, today = Path(folder), today or datetime.now(UTC).date()
    days = [today - timedelta(n) for n in range(max_days, 0, -1)]
    with ProcessPoolExecutor(workers) as pool:
        got = list(pool.map(fetch_day, [folder] * len(days), days))
    print(f"Ship positions: {sum(got)} of the last {len(days)} days", file=sys.stderr)
    for path in Path(folder, "positions").glob("*.csv.gz"):
        if date.fromisoformat(path.name[:10]) < today - timedelta(KEEP_DAYS):
            path.unlink()

    old = read(folder / "all.csv")
    rows = (
        [r for r in old if r["country"] == "Finland"],
        [r for r in old if r["country"] != "Finland"],
    )
    start = today - timedelta(min(FINLAND_DAYS, max_days))
    finnish = merge(rows[0], list(clean(finland.visits(start, today))), f"{start}T00:00Z")
    others = rows[1]
    if saved := sorted(p.name[:10] for p in Path(folder, "positions").glob("*.csv.gz")):
        since = date.fromisoformat(saved[0]) + timedelta(SETTLE_DAYS)
        others = merge(others, list(clean(visits.visit_log(load(folder)))), f"{since}T00:00Z")
    link(finnish + others)
    groups = write(folder, finnish + others)
    print(f"{len(groups['all.csv'])} visits in {len(groups)} files", file=sys.stderr)
    if not any(got[-7:]):
        # Still saves what it has, but tells whoever runs it that the source has gone quiet.
        raise SystemExit("No Danish ship positions were published for the last 7 days.")
