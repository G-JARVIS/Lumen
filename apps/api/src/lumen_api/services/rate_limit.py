import time
from collections import defaultdict, deque
from typing import Protocol

from redis.asyncio import Redis
from redis.exceptions import RedisError

from lumen_api.domain.errors import RateLimitError


class RateLimiter(Protocol):
    async def check(self, *, key: str, limit: int, window_seconds: int) -> None: ...


class InMemoryRateLimiter:
    """Simple sliding-window in-memory rate limiter for tests and local fallback."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def reset(self) -> None:
        self._hits.clear()

    async def check(self, *, key: str, limit: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket = self._hits[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            raise RateLimitError(
                details={"retry_after_seconds": window_seconds},
            )
        bucket.append(now)


class RedisWithFallbackRateLimiter:
    """Fixed-window Redis rate limiter that falls back to in-memory if Redis is unavailable."""

    def __init__(
        self,
        redis_url: str,
        *,
        connect_timeout_seconds: float = 0.25,
        socket_timeout_seconds: float = 0.5,
        retry_after_seconds: float = 30.0,
    ) -> None:
        self._redis_url = redis_url
        self._client: Redis | None = None
        self._fallback = InMemoryRateLimiter()
        self._connect_timeout = connect_timeout_seconds
        self._socket_timeout = socket_timeout_seconds
        self._retry_after = retry_after_seconds
        self._down_until = 0.0

    def reset_fallback(self) -> None:
        self._fallback.reset()

    def _get_client(self) -> Redis:
        if self._client is None:
            self._client = Redis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=self._connect_timeout,
                socket_timeout=self._socket_timeout,
            )
        return self._client

    async def check(self, *, key: str, limit: int, window_seconds: int) -> None:
        if time.monotonic() < self._down_until:
            await self._fallback.check(key=key, limit=limit, window_seconds=window_seconds)
            return
        try:
            client = self._get_client()
            window_bucket = int(time.time()) // window_seconds
            redis_key = f"rl:{key}:{window_bucket}"
            count = int(await client.incr(redis_key))
            if count == 1:
                await client.expire(redis_key, window_seconds)
            if count > limit:
                raise RateLimitError(details={"retry_after_seconds": window_seconds})
        except (RedisError, OSError):
            self._down_until = time.monotonic() + self._retry_after
            await self._fallback.check(key=key, limit=limit, window_seconds=window_seconds)
