"""Turn thinned positions into stops, and stops at terminals into a visit log."""

from collections import Counter
from dataclasses import dataclass
from math import cos, hypot, radians
from statistics import median

from .places import NEAR_KM, PLACES, QUAY_KM, TERMINALS

STILL = 0.5  # knots; below this a ship counts as stopped
MIN_STOP = 3600  # seconds; shorter stops are ignored
SPLIT = 3 * 3600  # a gap or movement this long ends a stop
SILENT = 3 * 24 * 3600  # longest silence bridged when a ship reappears at the same spot
SWING_KM = 0.06  # a ship at anchor drifts around its anchor by more than this
SAME_KM = 1.0  # a ship that has moved further than this is at a new stop
LOST = 6 * 3600  # seconds without a signal before we say the ship left coverage
DRAUGHT = 0.5  # metres; smaller changes are not read as loading or unloading


def km(lat1, lon1, lat2, lon2):
    return hypot((lat1 - lat2) * 111.2, (lon1 - lon2) * 111.2 * cos(radians((lat1 + lat2) / 2)))


@dataclass
class Stop:
    start: int
    end: int
    lat: float
    lon: float
    first: int  # index of the first and last fix in the track
    last: int
    moored: bool


def terminal_at(lat, lon):
    for name, (_, (south, north, west, east)) in TERMINALS.items():
        if south <= lat <= north and west <= lon <= east:
            return name
    return None


def place_name(stop):
    if name := terminal_at(stop.lat, stop.lon):
        return name
    distance, name = min((km(stop.lat, stop.lon, *at), name) for name, at in PLACES.items())
    if distance <= NEAR_KM:
        return name
    return f"Quay at {stop.lat:.2f}N {stop.lon:.2f}E"


def at_quay(fixes, lat, lon):
    """Crews often forget to change the status, so also look at how still the ship lay."""
    status = Counter(f["status"] for f in fixes).most_common(1)[0][0]
    if status == "At anchor":
        return False
    known = terminal_at(lat, lon) or min(km(lat, lon, *at) for at in PLACES.values()) < QUAY_KM
    if status != "Moored" and not known:
        return False  # a calm anchorage looks just as still as a quay
    drift = sorted(km(f["lat"], f["lon"], lat, lon) for f in fixes)
    return drift[len(drift) * 9 // 10] < SWING_KM


def find_stops(track):
    """Group consecutive still fixes. `track` is one ship's positions in time order."""
    groups = []
    for i, p in enumerate(track):
        if p["sog"] is None or p["sog"] >= STILL:
            continue
        if groups:
            before, start = track[groups[-1][-1]], track[groups[-1][0]]
            # Some ships go silent at the quay. If the very next signal is from the same spot,
            # the ship most likely never left.
            silent = i == groups[-1][-1] + 1 and p["ts"] - before["ts"] < SILENT
            if (silent or p["ts"] - before["ts"] < SPLIT) and km(
                p["lat"], p["lon"], start["lat"], start["lon"]
            ) < SAME_KM:
                groups[-1].append(i)
                continue
        groups.append([i])
    stops = []
    for group in groups:
        fixes = [track[i] for i in group]
        if fixes[-1]["ts"] - fixes[0]["ts"] < MIN_STOP:
            continue
        lat, lon = median(f["lat"] for f in fixes), median(f["lon"] for f in fixes)
        stops.append(
            Stop(
                fixes[0]["ts"],
                fixes[-1]["ts"],
                lat,
                lon,
                group[0],
                group[-1],
                at_quay(fixes, lat, lon),
            )
        )
    return stops


def merge_visits(stops):
    """Join stops at the same terminal when the ship only moved between quays."""
    merged = []
    for stop in stops:
        name = terminal_at(stop.lat, stop.lon)
        if merged and name and stop.start - merged[-1].end < LOST:
            before = merged[-1]
            if terminal_at(before.lat, before.lon) == name:
                before.end, before.last = stop.end, stop.last
                before.moored = before.moored or stop.moored
                continue
        merged.append(stop)
    return merged


def region(lat, lon):
    """Rough name for the water where a ship was first or last heard."""
    if lat < 54.5 and 8.2 <= lon <= 10.3:
        return "Elbe or Kiel Canal"
    if lat > 57.75:
        return "Skagerrak"
    if lon < 8.2 or (lat > 57.0 and lon < 9.9):
        return "North Sea"
    if lon > 14.2 or (lon > 12.8 and lat < 56.0):
        return "Baltic Sea"
    if lat < 54.9 and lon > 10.0:
        return "western Baltic Sea"
    return "Danish waters"


def neighbour(track, stops, index, step):
    """The last port before (step -1) or first port after (step 1) a stop: (text, kind, time).

    Waiting at anchor is not a port call, so ships at anchor are followed further.
    """
    at = stops[index].first if step < 0 else stops[index].last
    target = index + step
    while 0 <= target < len(stops) and not stops[target].moored:
        target += step
    other = stops[target] if 0 <= target < len(stops) else None
    if other:
        goal = other.last if step < 0 else other.first
    else:
        goal = 0 if step < 0 else len(track) - 1
    # Walk outwards; after a long silence the ship may have called somewhere we cannot see.
    while at != goal:
        if abs(track[at + step]["ts"] - track[at]["ts"]) > LOST:
            p = track[at]
            return region(p["lat"], p["lon"]), "left_coverage", p["ts"]
        at += step
    if other:
        return place_name(other), "port", other.end if step < 0 else other.start
    p = track[at]
    return region(p["lat"], p["lon"]), "last_seen", p["ts"]


def draught(track, start, end):
    values = [p["draught"] for p in track if start <= p["ts"] <= end and p["draught"]]
    return values[-1] if values else None


def cargo_guess(arrived, left):
    """A guess only: crews type the draught in by hand and often update it late or never."""
    if arrived is None or left is None:
        return "unknown"
    if left - arrived >= DRAUGHT:
        return "probably loaded"
    if arrived - left >= DRAUGHT:
        return "probably unloaded"
    return "no change reported"


def visits(track, data_start, data_end):
    """Return one dict per terminal stop in a ship's track."""
    stops = merge_visits(find_stops(track))
    found = []
    for i, stop in enumerate(stops):
        terminal = terminal_at(stop.lat, stop.lon)
        if not terminal:
            continue
        came, came_kind, came_at = neighbour(track, stops, i, -1)
        went, went_kind, went_at = neighbour(track, stops, i, 1)
        arrived = draught(track, stop.start - 6 * 3600, stop.start + 1800)
        left = draught(track, stop.end, stop.end + 6 * 3600)
        after = [
            p["destination"] for p in track
            if stop.end <= p["ts"] <= stop.end + 6 * 3600 and p["destination"]
        ]  # fmt: skip
        found.append({
            "country": TERMINALS[terminal][0],
            "terminal": terminal,
            "arrival": stop.start,
            "departure": stop.end,
            "arrival_seen": stop.start - data_start > 1800,
            "departure_seen": data_end - stop.end > 1800,
            "lat": round(stop.lat, 5), "lon": round(stop.lon, 5),
            "came_from": came, "came_from_kind": came_kind, "came_from_time": came_at,
            "went_to": went, "went_to_kind": went_kind, "went_to_time": went_at,
            "reported_destination": after[-1] if after else None,
            "draught_arrival": arrived, "draught_departure": left,
            "cargo_guess": cargo_guess(arrived, left) if data_end - stop.end > 1800 else "unknown",
        })  # fmt: skip
    return found


def ship_facts(db):
    """{mmsi: facts}. The most often reported value wins, because crews mistype them."""
    facts = {}
    for key in ("imo", "name", "callsign", "length", "width"):
        for r in db.execute(
            f"SELECT mmsi, {key} AS v FROM ships WHERE {key} IS NOT NULL"
            f" GROUP BY mmsi, {key} ORDER BY COUNT(*)"
        ):
            facts.setdefault(r["mmsi"], {})[key] = r["v"]
    return facts


def visit_log(db):
    """Every terminal visit in the store, oldest first."""
    start, end = db.execute("SELECT MIN(ts), MAX(ts) FROM positions").fetchone()
    facts = ship_facts(db)
    log = []
    near = " OR ".join("(lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?)" for _ in TERMINALS)
    args = [edge for _, box in TERMINALS.values() for edge in box]
    ships = db.execute(
        f"SELECT DISTINCT mmsi FROM positions WHERE sog < {STILL} AND ({near})", args
    )
    for (mmsi,) in ships.fetchall():
        track = db.execute("SELECT * FROM positions WHERE mmsi = ? ORDER BY ts", (mmsi,)).fetchall()
        blank = dict.fromkeys(("imo", "name", "callsign", "length", "width"))
        ship = {"mmsi": mmsi, **blank, **facts.get(mmsi, {})}
        log += [{**ship, **v} for v in visits(track, start, end)]
    return sorted(log, key=lambda v: (v["arrival"], v["mmsi"]))
