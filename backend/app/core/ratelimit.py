"""Fixed-window rate limiting for upload endpoints (Redis-backed, in-memory fallback)."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable

from fastapi import Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.errors import RateLimitedError

logger = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, redis: Redis | None = None) -> None:
        self.redis = redis
        self._memory: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))

    async def hit(self, key: str, limit: int, window: int = 60) -> tuple[bool, int]:
        """Record one hit. Returns (allowed, seconds_until_reset)."""
        bucket = int(time.time()) // window
        reset_in = window - int(time.time()) % window
        if self.redis is not None:
            try:
                redis_key = f"rl:{key}:{bucket}"
                count = await self.redis.incr(redis_key)
                if count == 1:
                    await self.redis.expire(redis_key, window)
                return count <= limit, reset_in
            except RedisError as exc:  # degrade gracefully, never block uploads on Redis
                logger.warning("rate limiter falling back to memory: %s", exc)
        current_bucket, count = self._memory[key]
        count = count + 1 if current_bucket == bucket else 1
        self._memory[key] = (bucket, count)
        return count <= limit, reset_in


_limiter: RateLimiter | None = None


def get_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        settings = get_settings()
        redis = None if settings.app_env == "test" else Redis.from_url(settings.redis_url)
        _limiter = RateLimiter(redis)
    return _limiter


def reset_limiter() -> None:
    global _limiter
    _limiter = None


def rate_limit(scope: str) -> Callable[[Request], Awaitable[None]]:
    async def dependency(request: Request) -> None:
        limit = get_settings().upload_rate_limit_per_minute
        client = request.client.host if request.client else "unknown"
        allowed, reset_in = await get_limiter().hit(f"{scope}:{client}", limit)
        if not allowed:
            raise RateLimitedError(
                f"Too many {scope} requests, try again in {reset_in}s",
                details={"retry_after_seconds": reset_in},
            )

    return dependency
