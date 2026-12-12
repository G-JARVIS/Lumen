"""API tests are hermetic: no Redis needed; an unreachable Redis degrades fast."""

import time

import pytest

from lumen_api.core.config import Settings
from lumen_api.services.factories import _get_forecast_cache
from lumen_api.services.forecast_service import (
    InMemoryForecastCache,
    RedisWithFallbackForecastCache,
)
from lumen_api.services.rate_limit import RedisWithFallbackRateLimiter


def test_default_cache_backend_is_in_memory() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.cache_backend == "memory"
    assert isinstance(_get_forecast_cache(settings), InMemoryForecastCache)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "redis://127.0.0.1:1/0",  # connection refused
        "redis://10.255.255.1:6379/0",  # non-routable: exercises the connect timeout
        "redis://redis-host-that-does-not-exist.invalid:6379/0",  # DNS failure
    ],
)
async def test_unreachable_redis_cache_falls_back_quickly(url: str) -> None:
    cache = RedisWithFallbackForecastCache(
        url, connect_timeout_seconds=0.25, socket_timeout_seconds=0.25, retry_after_seconds=30.0
    )
    t0 = time.perf_counter()
    await cache.set_json("forecast:u1:x", {"v": 1}, ttl_seconds=60)
    first = time.perf_counter() - t0
    t1 = time.perf_counter()
    for i in range(200):
        await cache.set_json(f"forecast:u1:{i}", {"v": i}, ttl_seconds=60)
        assert await cache.get_json(f"forecast:u1:{i}") == {"v": i}
    await cache.invalidate_prefix("forecast:u1:")
    rest = time.perf_counter() - t1
    assert await cache.get_json("forecast:u1:x") is None
    print(f"\n{url}: first call {first * 1000:.0f} ms; next 401 calls {rest * 1000:.0f} ms")
    assert first < 3.0
    assert rest < 0.5  # circuit open: Redis is not retried on every call


@pytest.mark.asyncio
async def test_unreachable_redis_rate_limiter_falls_back_quickly() -> None:
    limiter = RedisWithFallbackRateLimiter(
        "redis://127.0.0.1:1/0", connect_timeout_seconds=0.25, socket_timeout_seconds=0.25
    )
    t0 = time.perf_counter()
    for _ in range(5):
        await limiter.check(key="login:1.2.3.4", limit=10, window_seconds=60)
    assert time.perf_counter() - t0 < 3.0


def test_redis_cache_client_follows_the_event_loop() -> None:
    """Celery tasks each run in their own ``asyncio.run`` loop while the cache is process-wide:
    a client from an earlier (closed) loop must not be reused (ADR-0015)."""
    import asyncio

    cache = RedisWithFallbackForecastCache("redis://127.0.0.1:1/0")

    async def client_ids() -> tuple[int, int]:
        return id(cache._redis), id(cache._redis)

    first_a, first_b = asyncio.run(client_ids())
    second_a, _ = asyncio.run(client_ids())
    assert first_a == first_b  # one client per loop
    assert second_a != first_a  # a new loop gets a new client
