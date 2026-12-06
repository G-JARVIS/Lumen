"""Baseline spending forecasters: Seasonal-Naive (7-day) and Moving-Average."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

import numpy as np

from ml.models.forecaster.interface import (
    COLD_START_MIN_DAYS,
    DailySpendPoint,
    ForecastPoint,
    ForecastResult,
)


def _dense_daily_series(
    user_series: Sequence[DailySpendPoint],
) -> tuple[list[date], list[int]]:
    """Fill missing calendar days with 0 minor units and sort chronologically."""
    if not user_series:
        return [], []
    by_day: dict[date, int] = {}
    for pt in user_series:
        by_day[pt.day] = by_day.get(pt.day, 0) + max(0, int(pt.amount_minor))
    start_day = min(by_day)
    end_day = max(by_day)
    days: list[date] = []
    values: list[int] = []
    cur = start_day
    while cur <= end_day:
        days.append(cur)
        values.append(by_day.get(cur, 0))
        cur += timedelta(days=1)
    return days, values


def _empirical_interval(
    point: float,
    residuals: Sequence[float],
) -> tuple[int, int, int]:
    """Compute monotonic non-negative (p10, p50, p90) minor units from empirical residuals."""
    if len(residuals) >= 5:
        q10, q50, q90 = np.quantile(residuals, [0.10, 0.50, 0.90])
        p10 = max(0, int(round(point + float(q10))))
        p50 = max(0, int(round(point + float(q50))))
        p90 = max(0, int(round(point + float(q90))))
    else:
        spread = max(100.0, 0.35 * point)
        p10 = max(0, int(round(point - spread)))
        p50 = max(0, int(round(point)))
        p90 = max(0, int(round(point + spread)))
    ordered = sorted((p10, p50, p90))
    return ordered[0], ordered[1], ordered[2]


class SeasonalNaiveForecaster:
    """7-day seasonal naive forecaster with empirical residual P10/P50/P90 intervals."""

    def __init__(self, season_length: int = 7) -> None:
        self.season_length = season_length
        self.model_name = f"seasonal_naive_{season_length}d"

    def forecast(
        self,
        user_series: Sequence[DailySpendPoint],
        horizon: int,
    ) -> ForecastResult:
        days, values = _dense_daily_series(user_series)
        history_days = len(days)
        low_conf = history_days < COLD_START_MIN_DAYS

        if history_days == 0:
            today = date.today()
            pts = tuple(
                ForecastPoint(
                    day=today + timedelta(days=i + 1),
                    point_minor=0,
                    p10_minor=0,
                    p50_minor=0,
                    p90_minor=0,
                )
                for i in range(horizon)
            )
            return ForecastResult(
                points=pts,
                total_point_minor=0,
                total_p10_minor=0,
                total_p50_minor=0,
                total_p90_minor=0,
                history_days=0,
                low_data_confidence=True,
                model_name=self.model_name,
            )

        residuals = [
            float(values[i] - values[i - self.season_length])
            for i in range(self.season_length, history_days)
        ]

        last_day = days[-1]
        pts_list: list[ForecastPoint] = []
        for step in range(1, horizon + 1):
            target_day = last_day + timedelta(days=step)
            if history_days >= self.season_length:
                idx = history_days - self.season_length + ((step - 1) % self.season_length)
                point = float(values[idx])
            else:
                point = float(np.mean(values))
            p10, p50, p90 = _empirical_interval(point, residuals)
            pts_list.append(
                ForecastPoint(
                    day=target_day,
                    point_minor=max(0, int(round(point))),
                    p10_minor=p10,
                    p50_minor=p50,
                    p90_minor=p90,
                )
            )

        return ForecastResult(
            points=tuple(pts_list),
            total_point_minor=sum(p.point_minor for p in pts_list),
            total_p10_minor=sum(p.p10_minor for p in pts_list),
            total_p50_minor=sum(p.p50_minor for p in pts_list),
            total_p90_minor=sum(p.p90_minor for p in pts_list),
            history_days=history_days,
            low_data_confidence=low_conf,
            model_name=self.model_name,
        )


class MovingAverageForecaster:
    """Trailing moving-average forecaster with empirical residual P10/P50/P90 intervals."""

    def __init__(self, window: int = 28) -> None:
        self.window = window
        self.model_name = f"moving_average_{window}d"

    def forecast(
        self,
        user_series: Sequence[DailySpendPoint],
        horizon: int,
    ) -> ForecastResult:
        days, values = _dense_daily_series(user_series)
        history_days = len(days)
        low_conf = history_days < COLD_START_MIN_DAYS

        if history_days == 0:
            today = date.today()
            pts = tuple(
                ForecastPoint(
                    day=today + timedelta(days=i + 1),
                    point_minor=0,
                    p10_minor=0,
                    p50_minor=0,
                    p90_minor=0,
                )
                for i in range(horizon)
            )
            return ForecastResult(
                points=pts,
                total_point_minor=0,
                total_p10_minor=0,
                total_p50_minor=0,
                total_p90_minor=0,
                history_days=0,
                low_data_confidence=True,
                model_name=self.model_name,
            )

        residuals: list[float] = []
        for i in range(1, history_days):
            start_idx = max(0, i - self.window)
            pred_i = float(np.mean(values[start_idx:i]))
            residuals.append(float(values[i]) - pred_i)

        point = float(np.mean(values[-self.window :]))
        p10, p50, p90 = _empirical_interval(point, residuals)
        point_int = max(0, int(round(point)))

        last_day = days[-1]
        pts_list = [
            ForecastPoint(
                day=last_day + timedelta(days=step),
                point_minor=point_int,
                p10_minor=p10,
                p50_minor=p50,
                p90_minor=p90,
            )
            for step in range(1, horizon + 1)
        ]

        return ForecastResult(
            points=tuple(pts_list),
            total_point_minor=sum(p.point_minor for p in pts_list),
            total_p10_minor=sum(p.p10_minor for p in pts_list),
            total_p50_minor=sum(p.p50_minor for p in pts_list),
            total_p90_minor=sum(p.p90_minor for p in pts_list),
            history_days=history_days,
            low_data_confidence=low_conf,
            model_name=self.model_name,
        )
