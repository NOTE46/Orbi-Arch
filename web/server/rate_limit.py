"""Pure stdlib bounded sliding-window rate limiter for ORBI-ARCH Web."""

from __future__ import annotations

import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from fastapi import Request


def _prune(bucket: deque[float], cutoff: float) -> None:
    while bucket and bucket[0] <= cutoff:
        bucket.popleft()


def _retry_after(bucket: deque[float], window_sec: float, now: float) -> int:
    if not bucket:
        return 1
    return max(1, math.ceil((bucket[0] + window_sec) - now))


class SlidingWindowRateLimiter:
    """In-memory sliding-window limiter with bounded tracked IP memory."""

    def __init__(
        self,
        *,
        ip_per_min: int = 3,
        ip_per_hour: int = 15,
        cached_per_min: int = 30,
        global_per_hour: int = 60,
        max_tracked_ips: int = 2_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ip_per_min = ip_per_min
        self.ip_per_hour = ip_per_hour
        self.cached_per_min = cached_per_min
        self.global_per_hour = global_per_hour
        self.max_tracked_ips = max_tracked_ips
        self._clock = clock
        self._cached_buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self._uncached_buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self._global_uncached: deque[float] = deque()

    def _evict_if_needed(self, table: OrderedDict[str, deque[float]], max_age: float, now: float) -> None:
        if len(table) < self.max_tracked_ips:
            return
        cutoff = now - max_age
        expired = [ip for ip, b in table.items() if not b or b[-1] <= cutoff]
        for ip in expired:
            table.pop(ip, None)
        while len(table) >= self.max_tracked_ips:
            table.popitem(last=False)

    def _get_bucket(self, table: OrderedDict[str, deque[float]], ip: str, max_age: float, now: float) -> deque[float]:
        bucket = table.get(ip)
        if bucket is not None:
            table.move_to_end(ip)
            _prune(bucket, now - max_age)
            return bucket
        self._evict_if_needed(table, max_age, now)
        bucket = deque()
        table[ip] = bucket
        return bucket

    def check_cached(self, ip: str) -> tuple[bool, int]:
        """Check per-IP cached/coalesced scan quota. Returns (allowed, retry_after_sec)."""
        now = self._clock()
        bucket = self._get_bucket(self._cached_buckets, ip, 60.0, now)
        if len(bucket) >= self.cached_per_min:
            return False, _retry_after(bucket, 60.0, now)
        bucket.append(now)
        return True, 0

    def check_uncached(self, ip: str) -> tuple[bool, int, str]:
        """Check per-IP and global uncached scan quotas. Returns (allowed, retry_after_sec, reason)."""
        now = self._clock()
        _prune(self._global_uncached, now - 3600.0)
        bucket = self._get_bucket(self._uncached_buckets, ip, 3600.0, now)

        hour_count = len(bucket)
        min_cutoff = now - 60.0
        min_entries = [ts for ts in bucket if ts > min_cutoff]

        if len(min_entries) >= self.ip_per_min:
            retry = max(1, math.ceil((min_entries[0] + 60.0) - now))
            return False, retry, "ip"
        if hour_count >= self.ip_per_hour:
            return False, _retry_after(bucket, 3600.0, now), "ip"
        if len(self._global_uncached) >= self.global_per_hour:
            return False, _retry_after(self._global_uncached, 3600.0, now), "global"

        bucket.append(now)
        self._global_uncached.append(now)
        return True, 0, ""


def get_client_ip(request: Request, trust_proxy_header: str = "") -> str:
    """Extract client IP, trusting a proxy header only when explicitly configured."""
    header_name = trust_proxy_header.strip()
    if header_name:
        forwarded = (request.headers.get(header_name) or "").strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client and request.client.host else "unknown"
