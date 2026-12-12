"""Forecast cache: Redis with an in-memory fallback (and an in-memory-only variant for tests).

Besides JSON values it offers ``add`` (set-if-absent with a TTL) and ``delete``, which the
per-user refresh debounce uses (ADR-0015).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Protocol

from redis.asyncio import Redis

logger = logging.getLogger("lumen_api.ml.forecast")


class ForecastCache(Protocol):
    async def get_json(self, key: str) -> dict[str, Any] | None: ...

    async def set_json(self, key: str, value: dict[str, Any], ttl_seconds: int) -> None: ...

    async def invalidate_prefix(self, prefix: str) -> None: ...

    async def add(self, key: str, ttl_seconds: int) -> bool:
        """Set ``key`` only if absent; True when this call set it."""
        ...

    async def delete(self, key: str) -> None: ...


class InMemoryForecastCache:
    """In-memory fallback cache for unit tests and offline environments (per process)."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}
        self._expires: dict[str, float] = {}

    def _alive(self, key: str) -> bool:
        exp = self._expires.get(key)
        if exp is not None and time.monotonic() >= exp:
            self._store.pop(key, None)
            self._expires.pop(key, None)
        return key in self._store

    async def get_json(self, key: str) -> dict[str, Any] | None:
        if not self._alive(key):
            return None
        loaded: dict[str, Any] = json.loads(self._store[key])
        return loaded

    async def set_json(self, key: str, value: dict[str, Any], ttl_seconds: int) -> None:
        self._store[key] = json.dumps(value)
        self._expires[key] = time.monotonic() + ttl_seconds

    async def invalidate_prefix(self, prefix: str) -> None:
        for k in [k for k in self._store if k.startswith(prefix)]:
            self._store.pop(k, None)
            self._expires.pop(k, None)

    async def add(self, key: str, ttl_seconds: int) -> bool:
        if self._alive(key):
            return False
        self._store[key] = "1"
        self._expires[key] = time.monotonic() + ttl_seconds
        return True

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)
        self._expires.pop(key, None)


class RedisWithFallbackForecastCache:
    """Redis-backed forecast cache with graceful in-memory fallback.

    Uses short connect/socket timeouts and, after a failure, skips Redis for
    ``retry_after_seconds`` so an unreachable Redis costs one timeout, not one per call.
    """

    def __init__(
        self,
        redis_url: str,
        *,
        connect_timeout_seconds: float = 0.25,
        socket_timeout_seconds: float = 0.5,
        retry_after_seconds: float = 30.0,
    ) -> None:
        self._url = redis_url
        self._connect_timeout = connect_timeout_seconds
        self._socket_timeout = socket_timeout_seconds
        self._client: Redis | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None
        self._fallback = InMemoryForecastCache()
        self._retry_after = retry_after_seconds
        self._down_until = 0.0

    @property
    def _redis(self) -> Redis:
        """A client bound to the running event loop. The instance is process-wide, and each
        Celery task runs in its own ``asyncio.run`` loop: a client created in an earlier loop
        fails with "Event loop is closed" (measured: the worker then wrote only to its in-memory
        fallback, so the API never saw its cache writes or debounce releases)."""
        loop = asyncio.get_running_loop()
        if self._client is None or self._client_loop is not loop:
            self._client = Redis.from_url(
                self._url,
                decode_responses=True,
                socket_connect_timeout=self._connect_timeout,
                socket_timeout=self._socket_timeout,
            )
            self._client_loop = loop
        return self._client

    def _redis_available(self) -> bool:
        return time.monotonic() >= self._down_until

    def _mark_down(self, exc: Exception) -> None:
        self._down_until = time.monotonic() + self._retry_after
        logger.warning("Redis forecast cache unavailable (%s); using in-memory fallback.", exc)

    async def get_json(self, key: str) -> dict[str, Any] | None:
        if self._redis_available():
            try:
                raw = await self._redis.get(key)
                if raw is None:
                    return None
                loaded: dict[str, Any] = json.loads(raw)
                return loaded
            except Exception as exc:
                self._mark_down(exc)
        return await self._fallback.get_json(key)

    async def set_json(self, key: str, value: dict[str, Any], ttl_seconds: int) -> None:
        if self._redis_available():
            try:
                await self._redis.set(key, json.dumps(value), ex=ttl_seconds)
                return
            except Exception as exc:
                self._mark_down(exc)
        await self._fallback.set_json(key, value, ttl_seconds)

    async def invalidate_prefix(self, prefix: str) -> None:
        # Always clear the fallback too: entries may have been written there while Redis was down.
        await self._fallback.invalidate_prefix(prefix)
        if self._redis_available():
            try:
                keys = [k async for k in self._redis.scan_iter(match=f"{prefix}*")]
                if keys:
                    await self._redis.delete(*keys)
            except Exception as exc:
                self._mark_down(exc)

    async def add(self, key: str, ttl_seconds: int) -> bool:
        if self._redis_available():
            try:
                return bool(await self._redis.set(key, "1", nx=True, ex=ttl_seconds))
            except Exception as exc:
                self._mark_down(exc)
        return await self._fallback.add(key, ttl_seconds)

    async def delete(self, key: str) -> None:
        await self._fallback.delete(key)
        if self._redis_available():
            try:
                await self._redis.delete(key)
            except Exception as exc:
                self._mark_down(exc)
