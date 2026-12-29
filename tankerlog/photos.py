"""Find logged tankers in Sentinel-2 satellite photos, and record their size and look.

Photos are the free 10-metre Sentinel-2 images in https://registry.opendata.aws/sentinel-2-l2a-cogs/.
Needs the optional packages: pip install '.[photos]'
"""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import httpx
import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import from_bounds
from scipy import ndimage

BUCKET = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/"
PIXEL = 10  # metres
CLOUD = (3, 8, 9, 10)  # scene classes: cloud shadow, cloud, cirrus


def scenes(tile, year, month):
    """Scene paths for a tile such as 32UPG (Kalundborg, the Great Belt and Stigsnæs)."""
    prefix = f"sentinel-s2-l2a-cogs/{int(tile[:-3])}/{tile[-3]}/{tile[-2:]}/{year}/{month}/"
    params = {"list-type": 2, "delimiter": "/", "prefix": prefix}
    text = httpx.get(BUCKET, params=params, timeout=60).raise_for_status().text
    return re.findall(rf"<Prefix>({prefix}S2[^/]+)/</Prefix>", text)


def scene_time(path):
    info = httpx.get(f"{BUCKET}{path}/{path.split('/')[-1]}.json", timeout=60).raise_for_status()
    return int(datetime.fromisoformat(info.json()["properties"]["datetime"]).timestamp())


def ships_at(db, ts, box, within=900):
    """Tankers in a (south, north, west, east) box at a moment, placed between their two fixes."""
    found = []
    south, north, west, east = box
    rows = db.execute(
        "SELECT * FROM positions WHERE ts BETWEEN ? AND ? ORDER BY mmsi, ts",
        (ts - within, ts + within),
    ).fetchall()
    tracks = {}
    for r in rows:
        tracks.setdefault(r["mmsi"], []).append(r)
    for mmsi, track in tracks.items():
        before = [r for r in track if r["ts"] <= ts]
        after = [r for r in track if r["ts"] > ts]
        if not before or not after:
            continue
        a, b = before[-1], after[0]
        part = (ts - a["ts"]) / (b["ts"] - a["ts"])
        lat = a["lat"] + part * (b["lat"] - a["lat"])
        lon = a["lon"] + part * (b["lon"] - a["lon"])
        if south <= lat <= north and west <= lon <= east:
            near = a if part < 0.5 else b
            found.append({"mmsi": mmsi, "lat": lat, "lon": lon, "sog": near["sog"],
                          "heading": near["heading"]})  # fmt: skip
    return found


class Scene:
    """Reads small windows of one scene over the network."""

    def __init__(self, path):
        self.path = path
        self.env = rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR")
        self.files = {}

    def read(self, name, lat, lon, half):
        """A square window, `half` metres each way, or None at the edge of the scene."""
        with self.env:
            if name not in self.files:
                self.files[name] = rasterio.open(f"{BUCKET}{self.path}/{name}.tif")
            file = self.files[name]
            (x,), (y,) = transform("EPSG:4326", file.crs, [lon], [lat])
            window = from_bounds(x - half, y - half, x + half, y + half, file.transform)
            window = window.round_offsets().round_lengths()
            data = file.read(window=window)
        size = round(2 * half / file.res[0])
        return data if data.shape[1:] == (size, size) else None

    def cloudy(self, lat, lon, half=500):
        """Share of the area that is cloud, cloud shadow or missing."""
        classes = self.read("SCL", lat, lon, half)
        return 1.0 if classes is None else float(np.isin(classes, (0, *CLOUD)).mean())


def measure(infrared, colour, reach=150):
    """Length, width (metres) and mean colour of the ship nearest the middle of a window.

    Water is dark in infrared, so a ship in open water stands out. Returns None when nothing
    ship-like stands out, and near land or quays, where a ship can't be told from its berth.
    """
    band = infrared.astype(float)
    water = np.median(band)
    noise = np.median(np.abs(band - water)) * 1.4826
    bright = band > water + max(6 * noise, 150)
    if bright.mean() > 0.06:
        return None
    middle = (np.array(band.shape) - 1) / 2

    def nearest(mask):
        labels, count = ndimage.label(mask, np.ones((3, 3)))
        best = None
        for label in range(1, count + 1):
            points = np.argwhere(labels == label)
            distance = np.linalg.norm(points - middle, axis=1).min() * PIXEL
            if len(points) >= 4 and distance <= reach and (best is None or distance < best[0]):
                best = distance, points
        return best

    if (best := nearest(bright)) is None:
        return None
    # A wake is fainter than the hull. Keep only what is bright compared with the hull itself.
    hull = np.percentile(band[tuple(best[1].T)], 80)
    if (best := nearest(band > water + 0.4 * (hull - water))) is None:
        return None
    points = best[1]
    if points.min() == 0 or (points.max(axis=0) == np.array(band.shape) - 1).any():
        return None
    centred = points - points.mean(axis=0)
    _, vectors = np.linalg.eigh(np.cov(centred.T))
    length = np.ptp(centred @ vectors[:, 1]) * PIXEL + PIXEL
    width = len(points) * PIXEL**2 / length
    if not 40 <= length <= 450 or length / width < 2:
        return None
    look = colour[:, points[:, 0], points[:, 1]].mean(axis=1)
    return {"length": round(float(length)), "width": round(float(width)),
            "colour": [round(float(c)) for c in look], "offset": round(float(best[0]))}  # fmt: skip


def sightings(db, tile, year, month, days=None, max_cloud=0.1):
    """Stored tankers in clear view in a tile's photos. `rgb` holds the 1200-metre cut-out."""
    if days is None:
        days = [r["day"] for r in db.execute("SELECT day FROM days")]
    stamps = {d.replace("-", "") for d in days}
    paths = [p for p in scenes(tile, year, month) if p.split("_")[-3] in stamps]
    jobs = []
    for path in paths:
        ts, scene = scene_time(path), Scene(path)
        with rasterio.Env(), rasterio.open(f"{BUCKET}{path}/SCL.tif") as file:
            xs, ys = zip(file.bounds[:2], file.bounds[2:], strict=True)
            lons, lats = transform(file.crs, "EPSG:4326", [*xs, *xs], [*ys, *reversed(ys)])
        box = (min(lats), max(lats), min(lons), max(lons))
        jobs.append((scene, ts, ships_at(db, ts, box)))

    def look(job):
        scene, ts, ships = job
        found = []
        for ship in ships:
            at = ship["lat"], ship["lon"]
            if scene.cloudy(*at) > max_cloud:
                continue
            infrared, rgb = scene.read("B08", *at, 600), scene.read("TCI", *at, 600)
            if infrared is None or rgb is None or (infrared == 0).mean() > 0.05:
                continue
            found.append({**ship, "ts": ts, "scene": scene.path.split("/")[-1],
                          "rgb": rgb, "measured": measure(infrared[0], rgb)})  # fmt: skip
        return found

    with ThreadPoolExecutor(4) as pool:
        return [s for found in pool.map(look, jobs) for s in found]


def rank(sighting, known):
    """Order known ships by how well their size and colour fit a sighting. Lower is closer.

    `known` maps a ship to its earlier sightings. The scales are rough measuring errors.
    """
    scores = []
    for ship, earlier in known.items():
        length, width = (np.median([e[k] for e in earlier]) for k in ("length", "width"))
        look = np.median([e["colour"] for e in earlier], axis=0)
        # Compare tint rather than brightness, which changes with the sun and the season.
        tint = look / look.sum() - np.array(sighting["colour"]) / sum(sighting["colour"])
        score = (
            ((sighting["length"] - length) / 15) ** 2
            + ((sighting["width"] - width) / 6) ** 2
            + float(((tint / 0.02) ** 2).sum())
        )
        scores.append((round(float(score), 2), ship))
    return sorted(scores, key=lambda s: s[0])


def save(db, found):
    """Remember the size and look of every measured ship."""
    with db:
        db.executemany(
            "INSERT OR REPLACE INTO looks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [
                (s["mmsi"], s["ts"], s["scene"], s["lat"], s["lon"], s["sog"],
                 s["measured"]["length"], s["measured"]["width"], *s["measured"]["colour"])
                for s in found if s["measured"]
            ],
        )  # fmt: skip


def known_ships(db, except_day=None):
    """{mmsi: saved looks}, optionally leaving out one day (YYYY-MM-DD)."""
    known = {}
    for r in db.execute(
        "SELECT * FROM looks WHERE ? IS NULL OR date(ts, 'unixepoch') != ?", (except_day,) * 2
    ):
        known.setdefault(r["mmsi"], []).append(
            {
                "length": r["length"],
                "width": r["width"],
                "colour": (r["red"], r["green"], r["blue"]),
            }
        )
    return known


def identify(db, path, lat, lon, limit=5):
    """Measure the ship at a point in a scene, and list the known ships that look most like it."""
    scene = Scene(path)
    infrared, rgb = scene.read("B08", lat, lon, 600), scene.read("TCI", lat, lon, 600)
    if infrared is None or rgb is None or not (seen := measure(infrared[0], rgb)):
        return None, []
    return seen, rank(seen, known_ships(db))[:limit]
