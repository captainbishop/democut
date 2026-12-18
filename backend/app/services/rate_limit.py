from __future__ import annotations

import os
import threading
import time
from collections import deque

from fastapi import HTTPException, Request

from .auth import AuthUser


class SlidingWindowLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

    def check(
        self,
        bucket: str,
        subject: str,
        *,
        limit: int,
        window_sec: float,
    ) -> tuple[bool, int]:
        """Record a hit if allowed. Returns (allowed, retry_after_sec)."""
        if (os.environ.get("DEMOCUT_DISABLE_RATE_LIMIT") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        ):
            return True, 0

        now = time.monotonic()
        cutoff = now - window_sec
        key = (bucket, subject)
        with self._lock:
            hits = self._buckets.get(key)
            if hits is None:
                hits = deque()
                self._buckets[key] = hits
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = max(1, int(window_sec - (now - hits[0])) + 1)
                return False, retry_after
            hits.append(now)
            return True, 0


rate_limiter = SlidingWindowLimiter()


def client_identifier(request: Request, user: AuthUser | None = None) -> str:
    if user is not None:
        return f"user:{user.id}"
    forwarded = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded:
        ip = forwarded.split(",", 1)[0].strip()
        if ip:
            return f"ip:{ip}"
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"


def enforce_rate_limit(
    request: Request,
    bucket: str,
    *,
    limit: int,
    window_sec: float,
    user: AuthUser | None = None,
    detail: str = "Too many requests. Please wait a moment and try again.",
) -> None:
    subject = client_identifier(request, user)
    allowed, retry_after = rate_limiter.check(
        bucket, subject, limit=limit, window_sec=window_sec
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=detail,
            headers={"Retry-After": str(retry_after)},
        )


__all__ = [
    "SlidingWindowLimiter",
    "client_identifier",
    "enforce_rate_limit",
    "rate_limiter",
]
