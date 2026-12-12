"""Write side of the spending forecast (ADR-0015): fit, forecast, store.

This is the only application code that runs a fitting forecaster. It runs in the Celery task
``lumen.ml.precompute_forecast`` (API worker), or inline after a write when Celery is off (tests).
The forecast and budget-risk endpoints only read what it stores.
"""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from lumen_api.domain.forecasting import (
    PRECOMPUTED_HORIZON_DAYS,
    DailySeries,
    ForecastDay,
    ForecastSnapshot,
    SeriesForecast,
    forecast_input_hash,
    refresh_debounce_key,
    snapshot_cache_key,
    snapshot_to_json,
)
from lumen_api.domain.repositories import AnalyticsRepository, ForecastSnapshotRepository
from lumen_api.services.forecast_cache import ForecastCache


def _ensure_repo_root_on_path() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "ml").is_dir():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            return parent
    return current.parents[5]


_ensure_repo_root_on_path()

from ml.models.forecaster.interface import (  # type: ignore[import-not-found]  # noqa: E402
    DailySpendPoint,
    Forecaster,
    ForecastResult,
)

logger = logging.getLogger("lumen_api.ml.forecast")


@dataclass(frozen=True, slots=True)
class PrecomputeOutcome:
    user_id: UUID
    skipped: bool  # True when a snapshot for exactly these inputs already existed
    input_hash: str
    model_version: str
    history_days: int
    series: int  # total + categories forecast
    compute_ms: int  # wall time of this call, including the reads


def to_series_forecast(category_id: UUID | None, fc: ForecastResult) -> SeriesForecast:
    return SeriesForecast(
        category_id=category_id,
        history_days=int(fc.history_days),
        low_data_confidence=bool(fc.low_data_confidence),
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


def to_points(pairs: DailySeries) -> list[DailySpendPoint]:
    return [DailySpendPoint(day=d, amount_minor=amt) for d, amt in pairs]


class ForecastPrecomputeService:
    def __init__(
        self,
        *,
        analytics_repo: AnalyticsRepository,
        snapshot_repo: ForecastSnapshotRepository,
        cache: ForecastCache,
        forecaster: Forecaster,
        model_version: str,
        horizon_days: int = PRECOMPUTED_HORIZON_DAYS,
        cache_ttl_seconds: int = 86400,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._analytics = analytics_repo
        self._snapshots = snapshot_repo
        self._cache = cache
        self._forecaster = forecaster
        self._version = model_version
        self._horizon = horizon_days
        self._ttl = cache_ttl_seconds
        self._clock = clock

    async def release_refresh_slot(self, user_id: UUID) -> None:
        """Called when the task starts: writes from now on schedule another run."""
        await self._cache.delete(refresh_debounce_key(user_id))

    async def compute(self, user_id: UUID, *, force: bool = False) -> PrecomputeOutcome:
        started = time.perf_counter()
        total, by_category = await self._analytics.get_daily_expense_series(user_id)
        input_hash = forecast_input_hash(
            total, by_category, model_version=self._version, horizon_days=self._horizon
        )
        existing = await self._snapshots.get(user_id)
        if (
            not force
            and existing is not None
            and existing.input_hash == input_hash
            and existing.model_version == self._version
        ):
            elapsed = int((time.perf_counter() - started) * 1000)
            return PrecomputeOutcome(
                user_id=user_id,
                skipped=True,
                input_hash=input_hash,
                model_version=self._version,
                history_days=existing.total.history_days,
                series=1 + len(existing.categories),
                compute_ms=elapsed,
            )

        total_fc = to_series_forecast(
            None, self._forecaster.forecast(to_points(total), self._horizon)
        )
        categories = tuple(
            to_series_forecast(cid, self._forecaster.forecast(to_points(pairs), self._horizon))
            for cid, pairs in by_category.items()
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        snapshot = ForecastSnapshot(
            user_id=user_id,
            model_version=self._version,
            input_hash=input_hash,
            horizon_days=self._horizon,
            total=total_fc,
            categories=categories,
            computed_at=self._clock(),
            compute_ms=elapsed,
        )
        await self._snapshots.upsert(snapshot)
        await self._cache.set_json(
            snapshot_cache_key(user_id, self._version, input_hash),
            snapshot_to_json(snapshot),
            self._ttl,
        )
        logger.info(
            "Forecast precomputed for user %s: %d series, %d history days, %d ms",
            user_id,
            1 + len(categories),
            total_fc.history_days,
            elapsed,
        )
        return PrecomputeOutcome(
            user_id=user_id,
            skipped=False,
            input_hash=input_hash,
            model_version=self._version,
            history_days=total_fc.history_days,
            series=1 + len(categories),
            compute_ms=elapsed,
        )
