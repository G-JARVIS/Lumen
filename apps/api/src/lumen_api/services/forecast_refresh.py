"""How a forecast refresh is requested (ADR-0015).

* ``DebouncedTaskRefresher`` (Celery): at most one queued precompute per user per window. The
  first request in a window sets a Redis key (SET NX EX) and queues the task with a countdown of
  one window; later requests in that window are absorbed. The task deletes the key when it
  starts, so writes made while it runs queue one more run. Sending runs in a thread and the
  request waits at most ``send_timeout_seconds``: with the broker down Celery blocks for seconds
  to minutes. A failed or slow send keeps the key until it expires, so an outage costs one short
  wait per user, not one per write; the next read or write after that asks again. Meanwhile the
  reader serves the stored (stale) result or the baseline, and never fits.
* ``InlineRefresher`` (no Celery: tests and local runs without a worker): computes immediately
  after a write. A read never triggers it, so no GET handler ever fits a model.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import UUID

from lumen_api.domain.forecasting import refresh_debounce_key
from lumen_api.services.forecast_cache import ForecastCache

logger = logging.getLogger("lumen_api.ml.forecast")


class ForecastRefresher(Protocol):
    async def request_refresh(self, user_id: UUID, *, from_read: bool) -> bool:
        """Ask for the user's forecast to be recomputed. True when a run is queued or done."""
        ...


class DebouncedTaskRefresher:
    def __init__(
        self,
        *,
        cache: ForecastCache,
        send: Callable[[UUID, float], None],
        window_seconds: float,
        send_timeout_seconds: float = 1.0,
    ) -> None:
        self._cache = cache
        self._send = send
        self._window = max(0.0, window_seconds)
        self._send_timeout = send_timeout_seconds
        # Outlives the countdown, so duplicates are absorbed until the task starts; expires on its
        # own if the task is lost, so refreshes are never blocked for long.
        self._slot_ttl = int(math.ceil(self._window)) * 2 + 30

    async def request_refresh(self, user_id: UUID, *, from_read: bool) -> bool:
        key = refresh_debounce_key(user_id)
        if not await self._cache.add(key, self._slot_ttl):
            return True  # already requested in this window
        try:
            await asyncio.wait_for(
                asyncio.to_thread(self._send, user_id, self._window), self._send_timeout
            )
        except Exception as exc:
            logger.warning("Forecast refresh dispatch failed for user %s: %r", user_id, exc)
            return False
        return True


class InlineRefresher:
    def __init__(self, compute: Callable[[UUID], Awaitable[object]]) -> None:
        self._compute = compute

    async def request_refresh(self, user_id: UUID, *, from_read: bool) -> bool:
        if from_read:
            return False
        try:
            await self._compute(user_id)
        except Exception:
            logger.exception("Inline forecast precompute failed for user %s", user_id)
            return False
        return True
