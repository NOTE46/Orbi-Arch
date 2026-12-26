"""Bounded pre-gzipped LRU response cache with TTL for ORBI-ARCH Web."""

from __future__ import annotations

import gzip
import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class CacheEntry:
    gz_bytes: bytes
    etag: str
    cached_at: float


class GzipLRUCache:
    """Bounded in-memory OrderedDict LRU cache storing pre-gzipped JSON payloads."""

    def __init__(
        self,
        *,
        ttl_sec: int = 900,
        max_entries: int = 40,
        max_bytes: int = 20 * 1024 * 1024,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl_sec = ttl_sec
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._clock = clock
        self._entries: OrderedDict[str, CacheEntry] = OrderedDict()
        self._total_bytes = 0

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    def _remove(self, key: str) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._total_bytes -= len(entry.gz_bytes)

    def _evict_expired(self, now: float) -> None:
        expired = [k for k, v in self._entries.items() if (now - v.cached_at) >= self.ttl_sec]
        for k in expired:
            self._remove(k)

    def get(self, key: str) -> CacheEntry | None:
        """Fetch an unexpired entry and mark it most-recently used."""
        now = self._clock()
        entry = self._entries.get(key)
        if entry is None:
            return None
        if (now - entry.cached_at) >= self.ttl_sec:
            self._remove(key)
            return None
        self._entries.move_to_end(key)
        return entry

    def set_json(self, key: str, json_bytes: bytes) -> CacheEntry | None:
        """Compress json_bytes and store it, evicting oldest entries to stay within limits."""
        now = self._clock()
        self._evict_expired(now)
        gz = gzip.compress(json_bytes, compresslevel=6)
        size = len(gz)
        if self.max_entries <= 0 or size > self.max_bytes:
            return None

        self._remove(key)
        while self._entries and (
            len(self._entries) >= self.max_entries or self._total_bytes + size > self.max_bytes
        ):
            oldest_key = next(iter(self._entries))
            self._remove(oldest_key)

        etag = f'"{hashlib.sha256(gz).hexdigest()[:16]}"'
        entry = CacheEntry(gz_bytes=gz, etag=etag, cached_at=now)
        self._entries[key] = entry
        self._total_bytes += size
        return entry
