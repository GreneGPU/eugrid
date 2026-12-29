"""Did buyers' jets go to the target's home city before the merger was announced?"""

import csv
import math
import re
from datetime import date, timedelta
from pathlib import Path

from .archive import tracks
from .deals import BASELINE, BUYERS, CITIES, DEALS, RADIUS_KM, WINDOW

FIRST_DAY = date(2023, 3, 12)  # adsb.lol has nothing earlier
GROUND = {"Denver": 5400, "Lakewood CO": 5400}  # feet; the other cities are below 1,000


def km(lat1, lon1, lat2, lon2):
    r = math.pi / 180
    x = (
        math.sin((lat2 - lat1) * r / 2) ** 2
        + math.cos(lat1 * r) * math.cos(lat2 * r) * math.sin((lon2 - lon1) * r / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(x))


def landed_near(track):
    """Cities the aircraft was near while on the ground or below about 3,000 feet."""
    out = set()
    for p in track:
        lat, lon, alt = p[1:4]
        if alt is None:
            continue
        for city, (clat, clon) in CITIES.items():
            if city in out or abs(lat - clat) > 0.5 or abs(lon - clon) > 0.7:
                continue
            low = alt == "ground" or alt < GROUND.get(city, 300) + 3000
            if low and km(lat, lon, clat, clon) <= RADIUS_KM:
                out.add(city)
    return out


def aircraft_by_day():
    out = {}
    for buyer, _, announced, _ in DEALS:
        for k in range(1, BASELINE + 1):
            day = date.fromisoformat(announced) - timedelta(days=k)
            if day >= FIRST_DAY:
                out.setdefault(day, set()).update(BUYERS[buyer][1].lower().split())
    return out


def summarise(track):
    return [track.get("r"), track.get("ownOp") or "", sorted(landed_near(track["trace"]))]


def fetch(folder):
    """{day: {hex: [registration, owner, cities]}}; days that cannot be read are None."""
    out = {}
    for day, aircraft in sorted(aircraft_by_day().items()):
        try:
            got = tracks(day, sorted(aircraft), folder)
        except ValueError as e:
            print(day, e)
            got = None
        out[day] = (
            None if got is None else {h: summarise(t) for h, t in got.items() if "trace" in t}
        )
    return out


def series(days, buyer, cities, announced):
    """Days before the announcement: with a visit, with any flight, with data. And the visits."""
    owner, jets = BUYERS[buyer]
    visits, flown, covered, log = set(), set(), set(), []
    for k in range(1, BASELINE + 1):
        day = announced - timedelta(days=k)
        seen = days.get(day)
        if seen is None:
            continue
        covered.add(k)
        for h in jets.lower().split():
            if h not in seen:
                continue
            reg, name, near = seen[h]
            if name and not re.search(owner, name, re.IGNORECASE):
                continue  # not (yet, or any longer) the buyer's jet that day
            flown.add(k)
            if set(near) & set(cities):
                visits.add(k)
                log.append((day, reg, k))
    return visits, flown, covered, log


def trips(ks, first, last):
    """Visits between two days; days in a row count once."""
    ks = {k for k in ks if first <= k <= last}
    return sum(k + 1 not in ks for k in ks)


def between(ks, first, last):
    return sum(first <= k <= last for k in ks)


def at_least(k, probabilities):
    """Chance of k or more hits when each has its own probability."""
    d = [1.0]
    for p in probabilities:
        d = [
            (d[i] if i < len(d) else 0) * (1 - p) + (d[i - 1] * p if i else 0)
            for i in range(len(d) + 1)
        ]
    return sum(d[k:])


def analyse(days):
    rows, log = [], []
    any_target, any_other = ([], []), ([], [])  # (visited in last block, share of all blocks)
    for buyer, target, announced, cities in DEALS:
        when = date.fromisoformat(announced)
        visits, flown, covered, seen = series(days, buyer, cities, when)
        now, base = between(covered, 1, WINDOW), between(covered, WINDOW + 1, BASELINE)
        row = {
            "buyer": buyer,
            "target": target,
            "announced": announced,
            "city": " + ".join(cities),
            "days_flown_last_60": between(flown, 1, WINDOW),
            "days_flown_before": between(flown, WINDOW + 1, BASELINE),
        }
        row["testable"] = bool(row["days_flown_last_60"] and row["days_flown_before"])
        rows.append(row)
        if not row["testable"]:
            continue
        row["visits_last_60"] = trips(visits, 1, WINDOW)
        row["visits_before"] = trips(visits, WINDOW + 1, BASELINE)
        row["days_covered_before"] = base
        row["expected_last_60"] = round(row["visits_before"] / base * now, 2)
        log += [(buyer, target, announced, d, reg, k) for d, reg, k in seen]
        others = [[c] for c in CITIES if c not in cities]
        elsewhere = [series(days, buyer, c, when)[0] for c in others]
        row["other_cities_last_60"] = sum(trips(v, 1, WINDOW) for v in elsewhere)
        row["other_cities_expected"] = round(
            sum(trips(v, WINDOW + 1, BASELINE) for v in elsewhere) / base * now, 1
        )
        for vs, (last, share) in [([visits], any_target), (elsewhere, any_other)]:
            for v in vs:
                blocks = [
                    trips(v, a, a + WINDOW - 1) > 0
                    for a in range(1, BASELINE, WINDOW)
                    if between(covered, a, a + WINDOW - 1) > 45
                ]
                last.append(blocks[0])
                share.append(sum(blocks) / len(blocks))
    return rows, log, any_target, any_other


def report(folder, out):
    rows, log, target, other = analyse(fetch(folder))
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    fields = max((list(r) for r in rows), key=len)
    with open(out / "deals.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        w.writerows(rows)
    with open(out / "visits.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["buyer", "target", "announced", "visit", "jet", "days_before"])
        w.writerows(log)
    used = [r for r in rows if r["testable"]]
    print(f"{len(used)} of {len(rows)} deals can be tested")
    for label, a, b in [
        ("target cities", "visits_last_60", "expected_last_60"),
        ("other cities", "other_cities_last_60", "other_cities_expected"),
    ]:
        print(f"{label}: {sum(r[a] for r in used)} visits, {sum(r[b] for r in used):.1f} expected")
    for label, (last, share) in [("target cities", target), ("other cities", other)]:
        p = at_least(sum(last), share)
        print(
            f"{label}: visited in {sum(last)} of {len(last)}, {sum(share):.1f} expected, p={p:.4f}"
        )


if __name__ == "__main__":
    import sys

    report(*sys.argv[1:3])
