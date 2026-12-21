"""Lightweight sliding-window rate limiter for login, RAG/LLM, and public APIs."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import HTTPException, Request, status

from app.config import get_settings

__all__ = ["SlidingWindowRateLimiter", "rate_limit", "get_rate_limiter"]


class SlidingWindowRateLimiter:
    """In-memory async sliding-window rate limiter keyed by bucket + client IP."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def check(self, key: str, *, max_requests: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        async with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - bucket[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Please try again shortly.",
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)

    def reset(self) -> None:
        self._hits.clear()


_limiter = SlidingWindowRateLimiter()


def get_rate_limiter() -> SlidingWindowRateLimiter:
    return _limiter


def _client_ip(request: Request) -> str:
    """Best-effort client address for rate limiting.

    ``X-Forwarded-For`` is client-controlled up to the first trusted proxy:
    a proxy APPENDS the address it saw, so anything to the left of that is
    attacker-supplied. With ``SECURITY__TRUSTED_PROXY_COUNT=N`` the entry
    appended by the Nth proxy from the right is used; with the default (0)
    the header is ignored and the socket peer is used, so a spoofed header
    can never be used to dodge a limit.
    """
    trusted = get_settings().security.trusted_proxy_count
    forwarded = request.headers.get("x-forwarded-for")
    if trusted > 0 and forwarded:
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        if len(hops) >= trusted:
            return hops[-trusted]
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str, *, limit_attr: str, window_seconds: int = 60) -> Callable:
    """Build a FastAPI dependency enforcing a configurable per-IP rate limit."""

    async def _dependency(request: Request) -> None:
        settings = get_settings()
        if not settings.security.rate_limit_enabled:
            return
        max_requests = int(getattr(settings.security, limit_attr))
        ip = _client_ip(request)
        await _limiter.check(f"{bucket}:{ip}", max_requests=max_requests, window_seconds=window_seconds)

    return _dependency
