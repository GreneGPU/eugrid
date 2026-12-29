"""Read single aircraft out of adsb.lol's daily flight history without downloading whole days.

A day is one tar of 1-4 GB on GitHub, split in parts. Its tracks sit in 256 folders named after the
last two characters of the aircraft's hex code. The folders are in no useful order, but each is in one
piece, so a few small range requests find the right one.
"""

import concurrent.futures as cf
import gzip
import json
import os
import re
import threading
import time
from pathlib import Path

import urllib3

HOST = "https://github.com/adsblol"
INSTANCES = ("prod-0", "staging-0", "prod-0tmp", "staging-0tmp")
TRACK = re.compile(r"\./traces/(..)/(?:trace_full_(\w+)\.json)?")
PROBE = 131_072
CHUNK = 4_000_000
NEAR = 1_500_000  # stop searching and start reading
STEPS = (3_000_000, 1_200_000, 600_000)

_proxy = os.environ.get("HTTPS_PROXY")
_ca = {"ca_certs": os.environ["SSL_CERT_FILE"]} if os.environ.get("SSL_CERT_FILE") else {}
_http = (
    urllib3.ProxyManager(_proxy, maxsize=24, **_ca)
    if _proxy
    else urllib3.PoolManager(maxsize=24, **_ca)
)
_signed: dict[str, tuple[str, float]] = {}


def _get(url, first, last):
    """Bytes first..last of a release file, and its full size. (None, b"") if it does not exist."""
    for attempt in range(5):
        try:
            signed = _signed.get(url)
            if not signed or time.time() - signed[1] > 200:
                r = _http.request("GET", url, redirect=False, timeout=30)
                if r.status == 404:
                    return None, b""
                if r.status != 302:
                    raise OSError(f"status {r.status}")
                signed = _signed[url] = (r.headers["Location"], time.time())
            r = _http.request(
                "GET", signed[0], headers={"Range": f"bytes={first}-{last}"}, timeout=60
            )
            if r.status != 206:
                raise OSError(f"status {r.status}")
            size = int(r.headers["Content-Range"].split("/")[1])
            if len(r.data) != min(last, size - 1) - first + 1:
                raise OSError("short answer")
            return size, r.data
        except (OSError, urllib3.exceptions.HTTPError) as e:
            _signed.pop(url, None)
            error = e
            time.sleep(1.5 * (attempt + 1))
    raise OSError(f"{url}: {error}")


def parts(day):
    """The files that make up one day, as (url, size). Empty if the day was never published."""
    for inst in INSTANCES:
        tag = f"v{day:%Y.%m.%d}-planes-readsb-{inst}"
        base = f"{HOST}/globe_history_{day.year}/releases/download/{tag}/{tag}.tar"
        found = []
        for ext in (".aa", ".ab", ".ac", ".ad", ".ae"):
            size, _ = _get(base + ext, 0, 0)
            if size is None:
                break
            found.append((base + ext, size))
        if not found:
            size, _ = _get(base, 0, 0)
            if size is not None:
                found = [(base, size)]
        if found:
            return found
    return []


def headers(buf, base=0):
    """(position, name, size) of every tar entry that starts in buf, which begins at base."""
    i = buf.find(b"ustar")
    while i >= 0:
        h = i - 257
        if h >= 0 and (base + h) % 512 == 0:
            name = buf[h : h + 100].split(b"\0")[0].decode("latin1")
            size = buf[h + 124 : h + 135].split(b"\0")[0].strip()
            yield base + h, name, int(size or b"0", 8)
        i = buf.find(b"ustar", i + 5)


class Day:
    def __init__(self, files):
        self.files = files
        self.total = sum(n for _, n in files)
        self.lock = threading.Lock()
        self.known = []  # (position, folder), in file order
        self.order = {}

    def read(self, first, last):
        out, offset = b"", 0
        for url, size in self.files:
            if first < offset + size and last >= offset:
                out += _get(url, max(first - offset, 0), min(last - offset, size - 1))[1]
            offset += size
        return out

    def folders(self, at, width=None):
        width = width or PROBE
        found = headers(self.read(at, min(at + width, self.total) - 1), at)
        return [(p, m[1]) for p, n, _ in found if (m := TRACK.match(n))]

    def map(self):
        """Learn the order of the 256 folders."""
        for step in STEPS:
            at = [a - a % 512 for a in range(0, self.total, step)]
            with cf.ThreadPoolExecutor(24) as pool:
                self.known = [x for got in pool.map(self.folders, at) for x in got]
            self.order = {x: i for i, x in enumerate(dict.fromkeys(x for _, x in self.known))}
            if len(self.order) == 256:
                return
        raise ValueError(f"only {len(self.order)} of 256 folders: the published file is damaged")

    def bracket(self, rank):
        with self.lock:
            known = list(self.known)
        low = max((p for p, f in known if self.order[f] < rank), default=0)
        return low, min((p for p, f in known if self.order[f] >= rank), default=self.total)

    def find(self, folder, wanted):
        """The raw track files of the wanted aircraft in one folder."""
        rank, wanted, found = self.order[folder], set(wanted), {}
        low, high = self.bracket(rank)
        while high - low > NEAR:
            middle = (low + high) // 2
            middle -= middle % 512
            got = self.folders(middle) or self.folders(middle, 6 * PROBE)
            with self.lock:
                self.known.extend(got)
            if not got or self.bracket(rank) == (low, high):
                break
            low, high = self.bracket(rank)
        base = at = low
        buf = b""
        while at < self.total and wanted:
            buf += self.read(at, min(at + CHUNK, self.total) - 1)
            at = base + len(buf)
            passed = False
            for pos, name, size in headers(buf, base):
                m = TRACK.match(name)
                if m and m[2] in wanted:
                    start = pos - base + 512
                    if start + size > len(buf):
                        buf += self.read(at, base + start + size - 1)
                        at = base + len(buf)
                    found[m[2]] = buf[start : start + size]
                    wanted.discard(m[2])
                passed |= self.order[m[1]] > rank if m else pos > high
            if passed:
                break
            keep = 1_024_000 + len(buf) % 512
            base, buf = at - len(buf[-keep:]), buf[-keep:]
        return found


def tracks(day, aircraft, folder):
    """{hex: track} for the aircraft seen that day, or None if the day was never published.

    Kept in `folder`, so each day is only fetched once.
    """
    saved = Path(folder) / f"{day:%Y.%m.%d}.json"
    if saved.exists():
        return json.loads(saved.read_text())
    files = parts(day)
    out = None
    if files:
        tar = Day(files)
        tar.map()
        groups = {}
        for h in aircraft:
            groups.setdefault(h[-2:], []).append(h)
        out = {}
        with cf.ThreadPoolExecutor(8) as pool:
            for found in pool.map(tar.find, groups, groups.values()):
                for h, raw in found.items():
                    out[h] = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    saved.parent.mkdir(parents=True, exist_ok=True)
    part = saved.with_suffix(".part")
    part.write_text(json.dumps(out))
    part.rename(saved)
    return out
