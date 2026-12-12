from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

import redis
from fastapi import HTTPException, Request, status

from app.core.config import get_settings

_LOCK = threading.Lock()
_IN_MEMORY_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_NAMESPACE = "default"


def set_rate_limit_namespace(namespace: str) -> None:
    """Set the key prefix namespace (used to isolate test runs safely)."""
    global _NAMESPACE
    _NAMESPACE = namespace.strip() or "default"


def reset_in_memory_rate_limits() -> None:
    """Clear in-memory rate-limit counters (used by tests)."""
    with _LOCK:
        _IN_MEMORY_BUCKETS.clear()


def _client_identifier(request: Request) -> str:
    forwarded_for = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _check_redis_limit(
    key: str, *, max_requests: int, window_seconds: int
) -> tuple[bool, int] | None:
    """Attempt sliding-window counter in Redis; return None if Redis is unavailable."""
    settings = get_settings()
    if not settings.redis_url:
        return None
    try:
        client = redis.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=0.3,
            socket_timeout=0.3,
            decode_responses=True,
        )
        pipe = client.pipeline()
        pipe.incr(key)
        pipe.ttl(key)
        count_raw, ttl_raw = pipe.execute()
        count = int(count_raw)
        ttl = int(ttl_raw)
        if ttl < 0:
            client.expire(key, window_seconds)
            ttl = window_seconds
        allowed = count <= max_requests
        return allowed, max(1, ttl)
    except Exception:
        return None


def _check_memory_limit(
    key: str, *, max_requests: int, window_seconds: int
) -> tuple[bool, int]:
    now = time.monotonic()
    cutoff = now - window_seconds
    with _LOCK:
        bucket = _IN_MEMORY_BUCKETS[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= max_requests:
            retry_after = max(1, math.ceil(window_seconds - (now - bucket[0])))
            return False, retry_after
        bucket.append(now)
        return True, window_seconds


def enforce_rate_limit(
    request: Request,
    *,
    scope: str,
    max_requests: int,
    window_seconds: int,
) -> None:
    """Enforce per-IP sliding-window rate limits for sensitive auth/invite endpoints."""
    settings = get_settings()
    if not settings.rate_limit_enabled or max_requests <= 0 or window_seconds <= 0:
        return

    client_id = _client_identifier(request)
    key = f"orgmind:rl:{_NAMESPACE}:{scope}:{client_id}"
    redis_result = _check_redis_limit(
        key, max_requests=max_requests, window_seconds=window_seconds
    )
    if redis_result is not None:
        allowed, retry_after = redis_result
    else:
        allowed, retry_after = _check_memory_limit(
            key, max_requests=max_requests, window_seconds=window_seconds
        )

    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit_dependency(
    scope: str,
    *,
    limit_selector: Callable[[], tuple[int, int]],
) -> Callable[[Request], None]:
    """Create a FastAPI dependency applying rate limits per endpoint scope."""

    def _dependency(request: Request) -> None:
        max_requests, window_seconds = limit_selector()
        enforce_rate_limit(
            request,
            scope=scope,
            max_requests=max_requests,
            window_seconds=window_seconds,
        )

    return _dependency
