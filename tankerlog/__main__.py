"""Log tankers at oil terminals, and find them in satellite photos."""

import argparse
import csv
import sys
from datetime import date, timedelta
from pathlib import Path

from . import ingest, store, update, visits
from .update import iso, slug


def main():
    parser = argparse.ArgumentParser(prog="tankerlog", description=__doc__)
    parser.add_argument("--db", default="tankers.db")
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("ingest", help="download days of Danish ship history")
    get.add_argument("start", type=date.fromisoformat)
    get.add_argument("end", type=date.fromisoformat, help="inclusive")
    keep = commands.add_parser("update", help="bring a folder with the log up to date")
    keep.add_argument("folder")
    keep.add_argument("--days", type=int, default=update.KEEP_DAYS, help="how far back to look")
    keep.add_argument("--workers", type=int, default=2, help="days read at the same time")
    export = commands.add_parser("export", help="print visits for a group as CSV")
    export.add_argument("folder")
    export.add_argument("group", nargs="*", help="countries or terminals, e.g. Denmark Rostock")
    commands.add_parser("visits", help="print the visits in --db as CSV")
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

    if args.command == "update":
        update.update(args.folder, max_days=args.days, workers=args.workers)
        return

    if args.command in ("export", "visits"):
        table = csv.DictWriter(sys.stdout, update.COLUMNS, lineterminator="\n")
        if args.command == "visits":
            rows = update.clean(visits.visit_log(store.connect(args.db)))
        else:
            rows = update.read(Path(args.folder, "all.csv"))
            known = {slug(r[k]) for r in rows for k in ("country", "terminal")}
            wanted = {slug(g) for g in args.group}
            if missing := wanted - known:
                sys.exit(
                    f"No visits for: {', '.join(sorted(missing))}. Try: {', '.join(sorted(known))}"
                )
            rows = [
                r for r in rows if not wanted or wanted & {slug(r["country"]), slug(r["terminal"])}
            ]
        table.writeheader()
        table.writerows(rows)
        return

    db = store.connect(args.db)
    out = csv.writer(sys.stdout)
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
