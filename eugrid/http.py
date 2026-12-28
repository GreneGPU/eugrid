"""Shared upstream HTTP access with a small in-memory cache."""

import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict

import httpx

from . import __version__
from .errors import UpstreamAuth, UpstreamBusy, UpstreamError

# httpx logs full URLs at INFO, and ENTSO-E takes its token in the URL.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

MAX_CACHE_BYTES = 200_000_000


class Upstream:
    def __init__(self, transport=None):
        self._client = httpx.AsyncClient(
            timeout=60,
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": f"eugrid/{__version__}"},
        )
        self._cache: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._size = 0
        self._locks: dict[str, asyncio.Lock] = {}
        self._slots = asyncio.Semaphore(8)

    async def close(self):
        await self._client.aclose()

    def _store(self, key, ttl, body):
        if key in self._cache:
            self._size -= len(self._cache.pop(key)[1])
        self._cache[key] = (time.monotonic() + ttl, body)
        self._size += len(body)
        while self._size > MAX_CACHE_BYTES and self._cache:
            self._size -= len(self._cache.popitem(last=False)[1][1])

    async def get(self, source: str, url: str, params=None, ttl: float = 300, allow=()) -> bytes:
        """GET a URL. Identical concurrent requests share one upstream call.

        The cache key covers every parameter, including a caller's own token, so data
        fetched with one person's token is never served to another.
        """
        raw = json.dumps([url, params], sort_keys=True, default=str)
        key = hashlib.sha256(raw.encode()).hexdigest()
        lock = self._locks.setdefault(key, asyncio.Lock())
        try:
            async with lock:
                hit = self._cache.get(key)
                if hit and hit[0] > time.monotonic():
                    return hit[1]
                body = await self._fetch(source, url, params, allow)
                self._store(key, ttl, body)
                return body
        finally:
            if not lock.locked():
                self._locks.pop(key, None)

    async def _fetch(self, source, url, params, allow) -> bytes:
        try:
            async with self._slots:
                r = await self._client.get(url, params=params)
        except httpx.HTTPError as e:
            # The exception text can hold the URL, so only its type is reported.
            raise UpstreamError(f"{source} could not be reached ({type(e).__name__}).") from None
        if r.status_code == 200 or r.status_code in allow:
            return r.content
        if r.status_code in (401, 403):
            raise UpstreamAuth(f"{source} refused the request (HTTP {r.status_code}).")
        if r.status_code == 429:
            retry = r.headers.get("retry-after", "")
            raise UpstreamBusy(f"{source} is rate limiting requests.",
                               int(retry) if retry.isdigit() else 60)
        raise UpstreamError(f"{source} answered HTTP {r.status_code}.")
