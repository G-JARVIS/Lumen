from __future__ import annotations

import json
import logging
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from redis.asyncio import Redis

from lumen_api.domain.events import (
    BudgetChanged,
    TransactionCreated,
    TransactionDeleted,
    TransactionUpdated,
)
from lumen_api.domain.repositories import AnalyticsRepository, CategoryRepository
from lumen_api.services.budget_service import BudgetService, month_bounds, parse_month


def _ensure_repo_root_on_path() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "ml").is_dir():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            return parent
    return current.parents[5]


_ensure_repo_root_on_path()

from ml.models.forecaster.budget_risk import (  # type: ignore[import-not-found]  # noqa: E402
    estimate_budget_exceedance,
)
from ml.models.forecaster.interface import (  # type: ignore[import-not-found]  # noqa: E402
    DailySpendPoint,
    Forecaster,
    ForecastResult,
)
from ml.models.forecaster.lgbm_model import (  # type: ignore[import-not-found]  # noqa: E402
    LightGBMForecaster,
)

logger = logging.getLogger("lumen_api.ml.forecast")


class ForecastCache(Protocol):
    async def get_json(self, key: str) -> dict[str, Any] | None: ...

    async def set_json(self, key: str, value: dict[str, Any], ttl_seconds: int) -> None: ...

    async def invalidate_prefix(self, prefix: str) -> None: ...


class InMemoryForecastCache:
    """In-memory fallback cache for unit tests and offline environments."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    async def get_json(self, key: str) -> dict[str, Any] | None:
        raw = self._store.get(key)
        if raw is None:
            return None
        loaded: dict[str, Any] = json.loads(raw)
        return loaded

    async def set_json(self, key: str, value: dict[str, Any], ttl_seconds: int) -> None:
        _ = ttl_seconds
        self._store[key] = json.dumps(value)

    async def invalidate_prefix(self, prefix: str) -> None:
        keys = [k for k in self._store if k.startswith(prefix)]
        for k in keys:
            self._store.pop(k, None)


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
        self._redis: Redis = Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=connect_timeout_seconds,
            socket_timeout=socket_timeout_seconds,
        )
        self._fallback = InMemoryForecastCache()
        self._retry_after = retry_after_seconds
        self._down_until = 0.0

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


@dataclass(slots=True)
class ForecastDayItem:
    day: date
    point_minor: int
    p10_minor: int
    p50_minor: int
    p90_minor: int


@dataclass(slots=True)
class CategoryForecastItem:
    category_id: UUID | None
    category_name: str
    total_point_minor: int
    total_p10_minor: int
    total_p50_minor: int
    total_p90_minor: int
    low_data_confidence: bool


@dataclass(slots=True)
class UserForecastResult:
    horizon: int
    history_days: int
    low_data_confidence: bool
    model_name: str
    total_point_minor: int
    total_p10_minor: int
    total_p50_minor: int
    total_p90_minor: int
    daily: list[ForecastDayItem]
    by_category: list[CategoryForecastItem]
    cached: bool


@dataclass(slots=True)
class BudgetRiskItem:
    budget_id: UUID
    category_id: UUID
    category_name: str | None
    month: str
    effective_budget_minor: int
    spent_so_far_minor: int
    remaining_days: int
    projected_p10_minor: int
    projected_p50_minor: int
    projected_p90_minor: int
    exceed_probability: float
    risk_level: str
    low_data_confidence: bool


@dataclass(slots=True)
class UserBudgetRiskResult:
    month: str
    items: list[BudgetRiskItem]
    cached: bool


def _to_daily_points(pairs: list[tuple[date, int]]) -> list[DailySpendPoint]:
    return [DailySpendPoint(day=d, amount_minor=amt) for d, amt in pairs]


class ForecastService:
    """Application service for total/per-category spending forecasts and Monte Carlo budget risk."""

    def __init__(
        self,
        *,
        analytics_repo: AnalyticsRepository,
        category_repo: CategoryRepository,
        budget_service: BudgetService,
        cache: ForecastCache,
        forecaster: Forecaster | None = None,
        cache_ttl_seconds: int = 3600,
    ) -> None:
        self._analytics = analytics_repo
        self._categories = category_repo
        self._budgets = budget_service
        self._cache = cache
        self._forecaster: Forecaster = forecaster or LightGBMForecaster()
        self._ttl = cache_ttl_seconds

    async def invalidate_user_cache(self, user_id: UUID) -> None:
        await self._cache.invalidate_prefix(f"ml:forecast:{user_id}:")
        await self._cache.invalidate_prefix(f"ml:budget_risk:{user_id}:")

    async def handle_budget_changed(self, event: BudgetChanged) -> None:
        """Budgets feed budget risk only; the spending forecast itself does not depend on them."""
        await self._cache.invalidate_prefix(f"ml:budget_risk:{event.user_id}:")

    async def handle_transaction_event(
        self, event: TransactionCreated | TransactionUpdated | TransactionDeleted
    ) -> None:
        await self.invalidate_user_cache(event.user_id)

    async def get_forecast(self, *, user_id: UUID, horizon: int = 30) -> UserForecastResult:
        cache_key = f"ml:forecast:{user_id}:h{horizon}"
        cached_payload = await self._cache.get_json(cache_key)
        if cached_payload is not None:
            return UserForecastResult(
                horizon=int(cached_payload["horizon"]),
                history_days=int(cached_payload["history_days"]),
                low_data_confidence=bool(cached_payload["low_data_confidence"]),
                model_name=str(cached_payload["model_name"]),
                total_point_minor=int(cached_payload["total_point_minor"]),
                total_p10_minor=int(cached_payload["total_p10_minor"]),
                total_p50_minor=int(cached_payload["total_p50_minor"]),
                total_p90_minor=int(cached_payload["total_p90_minor"]),
                daily=[
                    ForecastDayItem(
                        day=date.fromisoformat(d["day"]),
                        point_minor=int(d["point_minor"]),
                        p10_minor=int(d["p10_minor"]),
                        p50_minor=int(d["p50_minor"]),
                        p90_minor=int(d["p90_minor"]),
                    )
                    for d in cached_payload["daily"]
                ],
                by_category=[
                    CategoryForecastItem(
                        category_id=(
                            UUID(c["category_id"]) if c["category_id"] is not None else None
                        ),
                        category_name=str(c["category_name"]),
                        total_point_minor=int(c["total_point_minor"]),
                        total_p10_minor=int(c["total_p10_minor"]),
                        total_p50_minor=int(c["total_p50_minor"]),
                        total_p90_minor=int(c["total_p90_minor"]),
                        low_data_confidence=bool(c["low_data_confidence"]),
                    )
                    for c in cached_payload["by_category"]
                ],
                cached=True,
            )

        total_pairs, cat_pairs_map = await self._analytics.get_daily_expense_series(user_id)
        total_fc: ForecastResult = self._forecaster.forecast(_to_daily_points(total_pairs), horizon)

        cats = await self._categories.list_for_user(user_id)
        cat_name_map = {c.id: c.name for c in cats}

        by_cat: list[CategoryForecastItem] = []
        for cid, pairs in cat_pairs_map.items():
            cat_fc = self._forecaster.forecast(_to_daily_points(pairs), horizon)
            by_cat.append(
                CategoryForecastItem(
                    category_id=cid,
                    category_name=(
                        cat_name_map.get(cid, "Uncategorized") if cid else "Uncategorized"
                    ),
                    total_point_minor=cat_fc.total_point_minor,
                    total_p10_minor=cat_fc.total_p10_minor,
                    total_p50_minor=cat_fc.total_p50_minor,
                    total_p90_minor=cat_fc.total_p90_minor,
                    low_data_confidence=cat_fc.low_data_confidence,
                )
            )
        by_cat.sort(key=lambda x: x.total_p50_minor, reverse=True)

        daily_items = [
            ForecastDayItem(
                day=pt.day,
                point_minor=pt.point_minor,
                p10_minor=pt.p10_minor,
                p50_minor=pt.p50_minor,
                p90_minor=pt.p90_minor,
            )
            for pt in total_fc.points
        ]

        result = UserForecastResult(
            horizon=horizon,
            history_days=total_fc.history_days,
            low_data_confidence=total_fc.low_data_confidence,
            model_name=total_fc.model_name,
            total_point_minor=total_fc.total_point_minor,
            total_p10_minor=total_fc.total_p10_minor,
            total_p50_minor=total_fc.total_p50_minor,
            total_p90_minor=total_fc.total_p90_minor,
            daily=daily_items,
            by_category=by_cat,
            cached=False,
        )

        serializable = {
            "horizon": result.horizon,
            "history_days": result.history_days,
            "low_data_confidence": result.low_data_confidence,
            "model_name": result.model_name,
            "total_point_minor": result.total_point_minor,
            "total_p10_minor": result.total_p10_minor,
            "total_p50_minor": result.total_p50_minor,
            "total_p90_minor": result.total_p90_minor,
            "daily": [{**asdict(d), "day": d.day.isoformat()} for d in result.daily],
            "by_category": [
                {
                    **asdict(c),
                    "category_id": str(c.category_id) if c.category_id is not None else None,
                }
                for c in result.by_category
            ],
        }
        await self._cache.set_json(cache_key, serializable, self._ttl)
        return result

    async def get_budget_risk(
        self, *, user_id: UUID, month: str | None = None
    ) -> UserBudgetRiskResult:
        now = datetime.now(UTC)
        effective_month = month or f"{now.year:04d}-{now.month:02d}"
        cache_key = f"ml:budget_risk:{user_id}:{effective_month}"
        cached_payload = await self._cache.get_json(cache_key)
        if cached_payload is not None:
            return UserBudgetRiskResult(
                month=str(cached_payload["month"]),
                items=[
                    BudgetRiskItem(
                        budget_id=UUID(item["budget_id"]),
                        category_id=UUID(item["category_id"]),
                        category_name=item["category_name"],
                        month=str(item["month"]),
                        effective_budget_minor=int(item["effective_budget_minor"]),
                        spent_so_far_minor=int(item["spent_so_far_minor"]),
                        remaining_days=int(item["remaining_days"]),
                        projected_p10_minor=int(item["projected_p10_minor"]),
                        projected_p50_minor=int(item["projected_p50_minor"]),
                        projected_p90_minor=int(item["projected_p90_minor"]),
                        exceed_probability=float(item["exceed_probability"]),
                        risk_level=str(item["risk_level"]),
                        low_data_confidence=bool(item["low_data_confidence"]),
                    )
                    for item in cached_payload["items"]
                ],
                cached=True,
            )

        month_start = parse_month(effective_month)
        _, next_month_start = month_bounds(month_start)
        month_end_date = next_month_start.date()
        today = now.date()
        remaining_days = max(0, (month_end_date - today).days)

        statuses = await self._budgets.list_budgets(user_id=user_id, month=effective_month)
        _, cat_pairs_map = await self._analytics.get_daily_expense_series(user_id)

        items: list[BudgetRiskItem] = []
        for st in statuses:
            pairs = cat_pairs_map.get(st.category_id, [])
            cat_fc = self._forecaster.forecast(_to_daily_points(pairs), remaining_days)
            risk = estimate_budget_exceedance(
                spent_so_far_minor=st.spent_minor,
                effective_budget_minor=st.effective_amount_minor,
                category_forecast=cat_fc,
            )
            items.append(
                BudgetRiskItem(
                    budget_id=st.id,
                    category_id=st.category_id,
                    category_name=st.category_name,
                    month=effective_month,
                    effective_budget_minor=risk.effective_budget_minor,
                    spent_so_far_minor=risk.spent_so_far_minor,
                    remaining_days=risk.remaining_days,
                    projected_p10_minor=risk.projected_p10_minor,
                    projected_p50_minor=risk.projected_p50_minor,
                    projected_p90_minor=risk.projected_p90_minor,
                    exceed_probability=risk.exceed_probability,
                    risk_level=risk.risk_level,
                    low_data_confidence=risk.low_data_confidence,
                )
            )
        items.sort(key=lambda x: x.exceed_probability, reverse=True)

        serializable = {
            "month": effective_month,
            "items": [
                {
                    **asdict(item),
                    "budget_id": str(item.budget_id),
                    "category_id": str(item.category_id),
                }
                for item in items
            ],
        }
        await self._cache.set_json(cache_key, serializable, self._ttl)
        return UserBudgetRiskResult(month=effective_month, items=items, cached=False)
