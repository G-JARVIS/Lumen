"""Precomputed spending forecasts (ADR-0015): snapshot types, input hash and cache keys.

A snapshot holds one forecast run for one user: daily P10/P50/P90 for ``horizon_days`` days, for
the total and for each category. Any shorter horizon is the first ``h`` days of it (the forecaster
is recursive and its fit does not depend on the horizon). Pure Python: no framework imports.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

#: Days stored per snapshot; the API accepts horizons 1..PRECOMPUTED_HORIZON_DAYS.
PRECOMPUTED_HORIZON_DAYS = 90
#: Bump when the stored payload layout or the hash recipe changes: old snapshots stop matching.
SNAPSHOT_SCHEMA = 1
#: Below this many days of history the forecaster uses its cold-start baseline (ADR-0007).
SUFFICIENT_HISTORY_DAYS = 60

DailySeries = list[tuple[date, int]]


class ForecastStatus(StrEnum):
    READY = "ready"  # stored result computed from exactly the current inputs
    STALE = "stale"  # stored result from older inputs; a refresh is queued
    COMPUTING = "computing"  # nothing usable stored: moving-average baseline, refresh queued


class DataSufficiency(StrEnum):
    NONE = "none"  # no expense history at all
    LIMITED = "limited"  # under SUFFICIENT_HISTORY_DAYS of history: cold-start baseline
    SUFFICIENT = "sufficient"


def data_sufficiency(history_days: int) -> DataSufficiency:
    if history_days <= 0:
        return DataSufficiency.NONE
    if history_days < SUFFICIENT_HISTORY_DAYS:
        return DataSufficiency.LIMITED
    return DataSufficiency.SUFFICIENT


@dataclass(frozen=True, slots=True)
class ForecastDay:
    day: date
    point_minor: int
    p10_minor: int
    p50_minor: int
    p90_minor: int


@dataclass(frozen=True, slots=True)
class SeriesForecast:
    """Forecast of one series: the user's total spend, or one category (``category_id``)."""

    category_id: UUID | None
    history_days: int
    low_data_confidence: bool
    model_name: str
    days: tuple[ForecastDay, ...]

    def first(self, horizon: int) -> tuple[ForecastDay, ...]:
        return self.days[:horizon]


@dataclass(frozen=True, slots=True)
class ForecastSnapshot:
    user_id: UUID
    model_version: str
    input_hash: str
    horizon_days: int
    total: SeriesForecast
    categories: tuple[SeriesForecast, ...]
    computed_at: datetime
    compute_ms: int

    @property
    def data_sufficiency(self) -> DataSufficiency:
        return data_sufficiency(self.total.history_days)


def forecast_input_hash(
    total: DailySeries,
    by_category: dict[UUID | None, DailySeries],
    *,
    model_version: str,
    horizon_days: int = PRECOMPUTED_HORIZON_DAYS,
) -> str:
    """SHA-256 of everything a forecast depends on: the daily expense series (total and per
    category), the forecaster version and the stored horizon. Equal hash, equal forecast."""
    canonical = {
        "schema": SNAPSHOT_SCHEMA,
        "model_version": model_version,
        "horizon_days": horizon_days,
        "total": [[d.isoformat(), int(a)] for d, a in sorted(total)],
        "categories": sorted(
            [
                str(cid) if cid is not None else "",
                [[d.isoformat(), int(a)] for d, a in sorted(pairs)],
            ]
            for cid, pairs in by_category.items()
        ),
    }
    blob = json.dumps(canonical, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def snapshot_cache_key(user_id: UUID, model_version: str, input_hash: str) -> str:
    """Content-addressed: a key can only ever hold the forecast for exactly these inputs."""
    return f"ml:forecast:{user_id}:{model_version}:{input_hash}"


def input_hash_cache_key(
    user_id: UUID, model_version: str, horizon_days: int, expense_version: UUID
) -> str:
    """Where the input hash of one version of the user's expense data is remembered.

    ``expense_version`` is a random token that the database renews in the same transaction as any
    write to the data, so a token never refers to two different histories.
    """
    return (
        f"ml:forecast_inputs:{user_id}:{model_version}:{SNAPSHOT_SCHEMA}:{horizon_days}:"
        f"{expense_version.hex}"
    )


def budget_risk_cache_prefix(user_id: UUID) -> str:
    return f"ml:budget_risk:{user_id}:"


def budget_risk_cache_key(
    user_id: UUID, model_version: str, month: str, input_hash: str, today: date
) -> str:
    # ``today`` because the remaining days of the month change daily; budgets are not in the
    # hash, so BudgetChanged clears budget_risk_cache_prefix(user_id).
    return f"{budget_risk_cache_prefix(user_id)}{model_version}:{month}:{input_hash}:{today}"


def refresh_debounce_key(user_id: UUID) -> str:
    return f"ml:forecast_refresh:{user_id}"


# --- JSON codec (DB payload column and Redis values) ---


def _days_to_json(days: tuple[ForecastDay, ...]) -> list[list[Any]]:
    return [[d.day.isoformat(), d.point_minor, d.p10_minor, d.p50_minor, d.p90_minor] for d in days]


def _days_from_json(raw: list[list[Any]]) -> tuple[ForecastDay, ...]:
    return tuple(
        ForecastDay(
            day=date.fromisoformat(str(r[0])),
            point_minor=int(r[1]),
            p10_minor=int(r[2]),
            p50_minor=int(r[3]),
            p90_minor=int(r[4]),
        )
        for r in raw
    )


def _series_to_json(s: SeriesForecast) -> dict[str, Any]:
    return {
        "category_id": str(s.category_id) if s.category_id is not None else None,
        "history_days": s.history_days,
        "low_data_confidence": s.low_data_confidence,
        "model_name": s.model_name,
        "days": _days_to_json(s.days),
    }


def _series_from_json(raw: dict[str, Any]) -> SeriesForecast:
    cid = raw.get("category_id")
    return SeriesForecast(
        category_id=UUID(str(cid)) if cid else None,
        history_days=int(raw["history_days"]),
        low_data_confidence=bool(raw["low_data_confidence"]),
        model_name=str(raw["model_name"]),
        days=_days_from_json(list(raw["days"])),
    )


def snapshot_payload(snapshot: ForecastSnapshot) -> dict[str, Any]:
    """The forecast itself (stored in the DB ``payload`` column)."""
    return {
        "schema": SNAPSHOT_SCHEMA,
        "total": _series_to_json(snapshot.total),
        "categories": [_series_to_json(c) for c in snapshot.categories],
    }


def snapshot_to_json(snapshot: ForecastSnapshot) -> dict[str, Any]:
    """Payload plus metadata (the Redis value)."""
    return {
        **snapshot_payload(snapshot),
        "user_id": str(snapshot.user_id),
        "model_version": snapshot.model_version,
        "input_hash": snapshot.input_hash,
        "horizon_days": snapshot.horizon_days,
        "computed_at": snapshot.computed_at.isoformat(),
        "compute_ms": snapshot.compute_ms,
    }


def snapshot_from_parts(
    *,
    user_id: UUID,
    model_version: str,
    input_hash: str,
    horizon_days: int,
    computed_at: datetime,
    compute_ms: int,
    payload: dict[str, Any],
) -> ForecastSnapshot:
    return ForecastSnapshot(
        user_id=user_id,
        model_version=model_version,
        input_hash=input_hash,
        horizon_days=horizon_days,
        total=_series_from_json(dict(payload["total"])),
        categories=tuple(_series_from_json(dict(c)) for c in payload["categories"]),
        computed_at=computed_at,
        compute_ms=compute_ms,
    )


def snapshot_from_json(raw: dict[str, Any]) -> ForecastSnapshot:
    return snapshot_from_parts(
        user_id=UUID(str(raw["user_id"])),
        model_version=str(raw["model_version"]),
        input_hash=str(raw["input_hash"]),
        horizon_days=int(raw["horizon_days"]),
        computed_at=datetime.fromisoformat(str(raw["computed_at"])),
        compute_ms=int(raw["compute_ms"]),
        payload=raw,
    )
