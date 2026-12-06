"""Common interface and data structures for spending forecasters."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol, runtime_checkable

COLD_START_MIN_DAYS = 60


@dataclass(frozen=True, slots=True)
class DailySpendPoint:
    """Single day's total spending in integer minor units (paise)."""

    day: date
    amount_minor: int


@dataclass(frozen=True, slots=True)
class ForecastPoint:
    """Single future day's point + P10/P50/P90 prediction interval in paise."""

    day: date
    point_minor: int
    p10_minor: int
    p50_minor: int
    p90_minor: int


@dataclass(frozen=True, slots=True)
class ForecastResult:
    """Complete forecast output for a horizon with cold-start metadata."""

    points: tuple[ForecastPoint, ...]
    total_point_minor: int
    total_p10_minor: int
    total_p50_minor: int
    total_p90_minor: int
    history_days: int
    low_data_confidence: bool
    model_name: str


@runtime_checkable
class Forecaster(Protocol):
    """Common interface for all spending forecasters."""

    model_name: str

    def forecast(
        self,
        user_series: Sequence[DailySpendPoint],
        horizon: int,
    ) -> ForecastResult:
        """Forecast daily spending and P10/P50/P90 intervals for ``horizon`` days."""
        ...
