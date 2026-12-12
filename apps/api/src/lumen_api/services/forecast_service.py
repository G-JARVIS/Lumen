"""Read side of the spending forecast and budget risk (ADR-0015).

Requests never fit a model. Each read needs the hash of the user's current expense series. It is
remembered per version of the data (``users.expense_version``), so the series is loaded and hashed
only on the first read after a write. The read then serves:

* ``ready``: the stored forecast computed from exactly these inputs (Redis, else the DB row);
* ``stale``: the stored forecast from older inputs, while a refresh is queued;
* ``computing``: no usable stored forecast (none yet, or another model version), so a 28-day
  moving-average baseline computed from the series, flagged low-confidence, while a refresh is
  queued.

Budget risk runs the Monte Carlo of ADR-0007 over the *stored* per-category quantiles and the live
budgets: a simulation over saved numbers, not a model fit. The only forecaster this module builds
is the moving-average baseline; ``tests/test_architecture.py`` keeps LightGBM and SARIMA out.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from lumen_api.domain.events import (
    BudgetChanged,
    TransactionCreated,
    TransactionDeleted,
    TransactionUpdated,
)
from lumen_api.domain.forecasting import (
    PRECOMPUTED_HORIZON_DAYS,
    DailySeries,
    DataSufficiency,
    ForecastDay,
    ForecastSnapshot,
    ForecastStatus,
    SeriesForecast,
    budget_risk_cache_key,
    budget_risk_cache_prefix,
    data_sufficiency,
    forecast_input_hash,
    input_hash_cache_key,
    snapshot_cache_key,
    snapshot_from_json,
    snapshot_to_json,
)
from lumen_api.domain.repositories import (
    AnalyticsRepository,
    CategoryRepository,
    ForecastSnapshotRepository,
)
from lumen_api.services.budget_service import BudgetService, month_bounds, parse_month

# Re-exported: callers and tests import the cache types from here.
from lumen_api.services.forecast_cache import (  # noqa: F401
    ForecastCache,
    InMemoryForecastCache,
    RedisWithFallbackForecastCache,
)
from lumen_api.services.forecast_refresh import ForecastRefresher


def _ensure_repo_root_on_path() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "ml").is_dir():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            return parent
    return current.parents[5]


_ensure_repo_root_on_path()

from ml.models.forecaster.baselines import (  # type: ignore[import-not-found]  # noqa: E402
    MovingAverageForecaster,
)
from ml.models.forecaster.budget_risk import (  # type: ignore[import-not-found]  # noqa: E402
    estimate_budget_exceedance,
)
from ml.models.forecaster.interface import (  # type: ignore[import-not-found]  # noqa: E402
    DailySpendPoint,
    ForecastPoint,
    ForecastResult,
)

BASELINE_MODEL_VERSION = "baseline-moving-average-28d"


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
    status: ForecastStatus
    data_sufficiency: DataSufficiency
    model_version: str
    input_hash: str
    computed_at: datetime
    refresh_queued: bool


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
    status: ForecastStatus
    model_version: str
    input_hash: str
    computed_at: datetime
    refresh_queued: bool


@dataclass(frozen=True, slots=True)
class _Resolved:
    snapshot: ForecastSnapshot
    status: ForecastStatus
    from_cache: bool
    refresh_queued: bool


def _to_points(pairs: DailySeries) -> list[DailySpendPoint]:
    return [DailySpendPoint(day=d, amount_minor=amt) for d, amt in pairs]


def _baseline_series(
    baseline: MovingAverageForecaster, category_id: UUID | None, pairs: DailySeries, horizon: int
) -> SeriesForecast:
    fc = baseline.forecast(_to_points(pairs), horizon)
    return SeriesForecast(
        category_id=category_id,
        history_days=int(fc.history_days),
        low_data_confidence=True,
        model_name=str(fc.model_name),
        days=tuple(
            ForecastDay(
                day=p.day,
                point_minor=int(p.point_minor),
                p10_minor=int(p.p10_minor),
                p50_minor=int(p.p50_minor),
                p90_minor=int(p.p90_minor),
            )
            for p in fc.points
        ),
    )


def _risk_days(series: SeriesForecast | None, remaining_days: int, today: date) -> ForecastResult:
    """The first ``remaining_days`` stored days of a category forecast, as the Monte Carlo input.

    A month further out than the stored horizon repeats the last stored day. A category with no
    history forecasts zero with low confidence, as the cold-start baseline did before.
    """
    if series is None or not series.days:
        start = today
        points = tuple(
            ForecastPoint(
                day=start + timedelta(days=i + 1),
                point_minor=0,
                p10_minor=0,
                p50_minor=0,
                p90_minor=0,
            )
            for i in range(remaining_days)
        )
        return ForecastResult(
            points=points,
            total_point_minor=0,
            total_p10_minor=0,
            total_p50_minor=0,
            total_p90_minor=0,
            history_days=0,
            low_data_confidence=True,
            model_name="none",
        )
    days = list(series.first(remaining_days))
    while len(days) < remaining_days:
        last = days[-1]
        days.append(
            ForecastDay(
                day=last.day + timedelta(days=1),
                point_minor=last.point_minor,
                p10_minor=last.p10_minor,
                p50_minor=last.p50_minor,
                p90_minor=last.p90_minor,
            )
        )
    points = tuple(
        ForecastPoint(
            day=d.day,
            point_minor=d.point_minor,
            p10_minor=d.p10_minor,
            p50_minor=d.p50_minor,
            p90_minor=d.p90_minor,
        )
        for d in days
    )
    return ForecastResult(
        points=points,
        total_point_minor=sum(p.point_minor for p in points),
        total_p10_minor=sum(p.p10_minor for p in points),
        total_p50_minor=sum(p.p50_minor for p in points),
        total_p90_minor=sum(p.p90_minor for p in points),
        history_days=series.history_days,
        low_data_confidence=series.low_data_confidence,
        model_name=series.model_name,
    )


class ForecastService:
    """Serves stored forecasts and budget risk; asks for a refresh when inputs changed."""

    def __init__(
        self,
        *,
        analytics_repo: AnalyticsRepository,
        category_repo: CategoryRepository,
        budget_service: BudgetService,
        snapshot_repo: ForecastSnapshotRepository,
        cache: ForecastCache,
        refresher: ForecastRefresher,
        model_version: str,
        horizon_days: int = PRECOMPUTED_HORIZON_DAYS,
        cache_ttl_seconds: int = 86400,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._analytics = analytics_repo
        self._categories = category_repo
        self._budgets = budget_service
        self._snapshots = snapshot_repo
        self._cache = cache
        self._refresher = refresher
        self._version = model_version
        self._horizon = horizon_days
        self._ttl = cache_ttl_seconds
        self._clock = clock
        self._baseline = MovingAverageForecaster(window=28)

    # --- triggers (writes) ---

    async def request_refresh(self, user_id: UUID) -> bool:
        """After a write that changes the expense history (import batch, categorisation)."""
        return await self._refresher.request_refresh(user_id, from_read=False)

    async def handle_transaction_event(
        self, event: TransactionCreated | TransactionUpdated | TransactionDeleted
    ) -> None:
        await self.request_refresh(event.user_id)

    async def handle_budget_changed(self, event: BudgetChanged) -> None:
        """Budgets feed budget risk only; the spending forecast itself does not depend on them."""
        await self._cache.invalidate_prefix(budget_risk_cache_prefix(event.user_id))

    # --- reads ---

    async def _current_input_hash(self, user_id: UUID) -> str:
        # The version is read before the series. A write landing in between makes this entry hold
        # the newer hash under a token that no later read can see, which is harmless.
        version = await self._snapshots.get_expense_version(user_id)
        key = (
            input_hash_cache_key(user_id, self._version, self._horizon, version)
            if version is not None
            else None
        )
        if key is not None:
            known = await self._cache.get_json(key)
            if known is not None:
                return str(known["input_hash"])
        total, by_category = await self._analytics.get_daily_expense_series(user_id)
        current = forecast_input_hash(
            total, by_category, model_version=self._version, horizon_days=self._horizon
        )
        if key is not None:
            await self._cache.set_json(key, {"input_hash": current}, self._ttl)
        return current

    async def _resolve(self, user_id: UUID) -> _Resolved:
        current = await self._current_input_hash(user_id)
        key = snapshot_cache_key(user_id, self._version, current)
        cached = await self._cache.get_json(key)
        if cached is not None:
            snap = snapshot_from_json(cached)
            if snap.user_id == user_id and snap.input_hash == current:
                return _Resolved(snap, ForecastStatus.READY, from_cache=True, refresh_queued=False)

        stored = await self._snapshots.get(user_id)
        if stored is not None and stored.model_version == self._version:
            if stored.input_hash == current:
                await self._cache.set_json(key, snapshot_to_json(stored), self._ttl)
                return _Resolved(
                    stored, ForecastStatus.READY, from_cache=False, refresh_queued=False
                )
            queued = await self._refresher.request_refresh(user_id, from_read=True)
            return _Resolved(stored, ForecastStatus.STALE, from_cache=False, refresh_queued=queued)

        started = time.perf_counter()
        total, by_category = await self._analytics.get_daily_expense_series(user_id)
        baseline = ForecastSnapshot(
            user_id=user_id,
            model_version=BASELINE_MODEL_VERSION,
            input_hash=current,
            horizon_days=self._horizon,
            total=_baseline_series(self._baseline, None, total, self._horizon),
            categories=tuple(
                _baseline_series(self._baseline, cid, pairs, self._horizon)
                for cid, pairs in by_category.items()
            ),
            computed_at=self._clock(),
            compute_ms=int((time.perf_counter() - started) * 1000),
        )
        if not total:
            # No expense history: the forecast is zero by definition and there is nothing to fit.
            return _Resolved(baseline, ForecastStatus.READY, from_cache=False, refresh_queued=False)
        queued = await self._refresher.request_refresh(user_id, from_read=True)
        return _Resolved(
            baseline, ForecastStatus.COMPUTING, from_cache=False, refresh_queued=queued
        )

    async def get_forecast(self, *, user_id: UUID, horizon: int = 30) -> UserForecastResult:
        horizon = max(1, min(horizon, self._horizon))
        r = await self._resolve(user_id)
        snap = r.snapshot
        names = {c.id: c.name for c in await self._categories.list_for_user(user_id)}
        computing = r.status is ForecastStatus.COMPUTING

        by_cat: list[CategoryForecastItem] = []
        for series in snap.categories:
            days = series.first(horizon)
            by_cat.append(
                CategoryForecastItem(
                    category_id=series.category_id,
                    category_name=(
                        names.get(series.category_id, "Uncategorized")
                        if series.category_id
                        else "Uncategorized"
                    ),
                    total_point_minor=sum(d.point_minor for d in days),
                    total_p10_minor=sum(d.p10_minor for d in days),
                    total_p50_minor=sum(d.p50_minor for d in days),
                    total_p90_minor=sum(d.p90_minor for d in days),
                    low_data_confidence=series.low_data_confidence or computing,
                )
            )
        by_cat.sort(key=lambda x: x.total_p50_minor, reverse=True)

        total_days = snap.total.first(horizon)
        return UserForecastResult(
            horizon=horizon,
            history_days=snap.total.history_days,
            low_data_confidence=snap.total.low_data_confidence or computing,
            model_name=snap.total.model_name,
            total_point_minor=sum(d.point_minor for d in total_days),
            total_p10_minor=sum(d.p10_minor for d in total_days),
            total_p50_minor=sum(d.p50_minor for d in total_days),
            total_p90_minor=sum(d.p90_minor for d in total_days),
            daily=[
                ForecastDayItem(
                    day=d.day,
                    point_minor=d.point_minor,
                    p10_minor=d.p10_minor,
                    p50_minor=d.p50_minor,
                    p90_minor=d.p90_minor,
                )
                for d in total_days
            ],
            by_category=by_cat,
            cached=r.from_cache,
            status=r.status,
            data_sufficiency=data_sufficiency(snap.total.history_days),
            model_version=snap.model_version,
            input_hash=snap.input_hash,
            computed_at=snap.computed_at,
            refresh_queued=r.refresh_queued,
        )

    async def get_budget_risk(
        self, *, user_id: UUID, month: str | None = None
    ) -> UserBudgetRiskResult:
        now = self._clock()
        effective_month = month or f"{now.year:04d}-{now.month:02d}"
        month_start = parse_month(effective_month)
        _, next_month_start = month_bounds(month_start)
        today = now.date()
        remaining_days = max(0, (next_month_start.date() - today).days)

        r = await self._resolve(user_id)
        snap = r.snapshot
        ready = r.status is ForecastStatus.READY
        cache_key = budget_risk_cache_key(
            user_id, snap.model_version, effective_month, snap.input_hash, today
        )
        if ready:
            hit = await self._cache.get_json(cache_key)
            if hit is not None:
                return UserBudgetRiskResult(
                    month=effective_month,
                    items=[_risk_item_from_json(i) for i in hit["items"]],
                    cached=True,
                    status=r.status,
                    model_version=snap.model_version,
                    input_hash=snap.input_hash,
                    computed_at=snap.computed_at,
                    refresh_queued=False,
                )

        statuses = await self._budgets.list_budgets(user_id=user_id, month=effective_month)
        by_category = {s.category_id: s for s in snap.categories}
        computing = r.status is ForecastStatus.COMPUTING

        items: list[BudgetRiskItem] = []
        for st in statuses:
            risk = estimate_budget_exceedance(
                spent_so_far_minor=st.spent_minor,
                effective_budget_minor=st.effective_amount_minor,
                category_forecast=_risk_days(
                    by_category.get(st.category_id), remaining_days, today
                ),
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
                    low_data_confidence=bool(risk.low_data_confidence) or computing,
                )
            )
        items.sort(key=lambda x: x.exceed_probability, reverse=True)

        if ready:
            await self._cache.set_json(
                cache_key, {"items": [_risk_item_to_json(i) for i in items]}, self._ttl
            )
        return UserBudgetRiskResult(
            month=effective_month,
            items=items,
            cached=False,
            status=r.status,
            model_version=snap.model_version,
            input_hash=snap.input_hash,
            computed_at=snap.computed_at,
            refresh_queued=r.refresh_queued,
        )


def _risk_item_to_json(item: BudgetRiskItem) -> dict[str, Any]:
    return {**asdict(item), "budget_id": str(item.budget_id), "category_id": str(item.category_id)}


def _risk_item_from_json(raw: dict[str, Any]) -> BudgetRiskItem:
    return BudgetRiskItem(
        budget_id=UUID(raw["budget_id"]),
        category_id=UUID(raw["category_id"]),
        category_name=raw["category_name"],
        month=str(raw["month"]),
        effective_budget_minor=int(raw["effective_budget_minor"]),
        spent_so_far_minor=int(raw["spent_so_far_minor"]),
        remaining_days=int(raw["remaining_days"]),
        projected_p10_minor=int(raw["projected_p10_minor"]),
        projected_p50_minor=int(raw["projected_p50_minor"]),
        projected_p90_minor=int(raw["projected_p90_minor"]),
        exceed_probability=float(raw["exceed_probability"]),
        risk_level=str(raw["risk_level"]),
        low_data_confidence=bool(raw["low_data_confidence"]),
    )
