"""Command line: python -m tankerlog ingest|visits|photos ..."""

import argparse
import csv
import sys
from datetime import UTC, date, datetime, timedelta

from . import ingest, store, visits

COLUMNS = [
    "terminal", "imo", "name", "mmsi", "length", "width", "arrival", "departure",
    "came_from", "came_from_kind", "went_to", "went_to_kind", "reported_destination",
    "draught_arrival", "draught_departure", "cargo_guess", "earlier_visits",
]  # fmt: skip


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%MZ")


def table(log):
    """Rows for people: readable times, blank where the visit runs past the data."""
    seen = {}
    for v in log:
        ship = v["imo"] or f"mmsi {v['mmsi']}"
        yield {
            **{c: v.get(c) for c in COLUMNS},
            "arrival": iso(v["arrival"]) if v["arrival_seen"] else None,
            "departure": iso(v["departure"]) if v["departure_seen"] else None,
            "went_to": v["went_to"] if v["departure_seen"] else None,
            "went_to_kind": v["went_to_kind"] if v["departure_seen"] else "still_there",
            "came_from": v["came_from"] if v["arrival_seen"] else None,
            "came_from_kind": v["came_from_kind"] if v["arrival_seen"] else "already_there",
            "earlier_visits": seen.get(ship, 0),
        }
        seen[ship] = seen.get(ship, 0) + 1


def main():
    parser = argparse.ArgumentParser(prog="tankerlog", description=__doc__)
    parser.add_argument("--db", default="tankers.db")
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("ingest", help="download days of Danish ship history")
    get.add_argument("start", type=date.fromisoformat)
    get.add_argument("end", type=date.fromisoformat, help="inclusive")
    commands.add_parser("visits", help="print the terminal visit log as CSV")
    look = commands.add_parser("photos", help="find stored tankers in a month of satellite photos")
    look.add_argument("tile", help="for example 32UPG for Kalundborg")
    look.add_argument("month", help="for example 2026-12")
    who = commands.add_parser("identify", help="suggest which known tanker a photo shows")
    who.add_argument("scene", help="for example S2A_32UPG_20261204_1_L2A")
    who.add_argument("lat", type=float)
    who.add_argument("lon", type=float)
    args = parser.parse_args()

    if args.command == "ingest":
        for n in range((args.end - args.start).days + 1):
            day = args.start + timedelta(n)
            print(day, file=sys.stderr)
            ingest.ingest(args.db, day)
        return

    db = store.connect(args.db)
    out = csv.writer(sys.stdout)
    if args.command == "visits":
        out.writerow(COLUMNS)
        out.writerows(row.values() for row in table(visits.visit_log(db)))
        return

    from . import photos

    if args.command == "photos":
        year, month = map(int, args.month.split("-"))
        found = photos.sightings(db, args.tile, year, month)
        photos.save(db, found)
        out.writerow(["time", "mmsi", "lat", "lon", "speed", "length", "width", "colour", "scene"])
        for s in found:
            m = s["measured"] or {}
            out.writerow([iso(s["ts"]), s["mmsi"], round(s["lat"], 5), round(s["lon"], 5), s["sog"],
                          m.get("length"), m.get("width"), m.get("colour"), s["scene"]])  # fmt: skip
        return

    _, tile, day, *_ = args.scene.split("_")
    path = next(
        (p for p in photos.scenes(tile, int(day[:4]), int(day[4:6])) if p.endswith(args.scene)),
        None,
    )
    if path is None:
        sys.exit("No such photo.")
    seen, likely = photos.identify(db, path, args.lat, args.lon)
    if not seen:
        sys.exit("No ship in open water stands out there.")
    print(f"About {seen['length']} m long and {seen['width']} m wide.")
    facts = visits.ship_facts(db)
    out.writerow(["difference", "imo", "name", "mmsi"])
    for score, mmsi in likely:
        ship = facts.get(mmsi, {})
        out.writerow([score, ship.get("imo"), ship.get("name"), mmsi])


if __name__ == "__main__":
    main()
