from functools import lru_cache

import redis

from app.core.config import get_settings


@lru_cache
def get_redis_client() -> redis.Redis:
    """Create a cached synchronous Redis client for queues, caching, and healthchecks."""
    settings = get_settings()
    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


def check_redis_health() -> tuple[bool, str | None]:
    """Ping Redis to verify connectivity."""
    try:
        client = get_redis_client()
        ok = bool(client.ping())
        return ok, None if ok else "Redis ping returned False"
    except Exception as exc:
        return False, str(exc)
