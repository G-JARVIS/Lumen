"""Seasonal ARIMA (SARIMAX) forecaster with 80% prediction intervals."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
import warnings

import numpy as np
from statsmodels.tsa.statespace.sarimax import SARIMAX

from ml.models.forecaster.baselines import MovingAverageForecaster, _dense_daily_series
from ml.models.forecaster.interface import (
    COLD_START_MIN_DAYS,
    DailySpendPoint,
    ForecastPoint,
    ForecastResult,
)


class SarimaForecaster:
    """Weekly-seasonal SARIMAX(1,0,1)(1,0,1,7) forecaster with cold-start fallback."""

    def __init__(
        self,
        *,
        order: tuple[int, int, int] = (1, 0, 1),
        seasonal_order: tuple[int, int, int, int] = (1, 0, 1, 7),
    ) -> None:
        self.model_name = "sarimax_weekly"
        self._order = order
        self._seasonal_order = seasonal_order
        self._cold_start_fallback = MovingAverageForecaster(window=28)

    def forecast(
        self,
        user_series: Sequence[DailySpendPoint],
        horizon: int,
    ) -> ForecastResult:
        days, values = _dense_daily_series(user_series)
        history_days = len(days)

        if history_days < COLD_START_MIN_DAYS or float(np.std(values)) < 1e-6:
            fallback = self._cold_start_fallback.forecast(user_series, horizon)
            return ForecastResult(
                points=fallback.points,
                total_point_minor=fallback.total_point_minor,
                total_p10_minor=fallback.total_p10_minor,
                total_p50_minor=fallback.total_p50_minor,
                total_p90_minor=fallback.total_p90_minor,
                history_days=history_days,
                low_data_confidence=history_days < COLD_START_MIN_DAYS,
                model_name=f"{self.model_name}_cold_start",
            )

        y = np.asarray(values, dtype=float)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = SARIMAX(
                    y,
                    order=self._order,
                    seasonal_order=self._seasonal_order,
                    enforce_stationarity=False,
                    enforce_invertibility=False,
                )
                fitted = model.fit(disp=False, maxiter=50)
                fc = fitted.get_forecast(steps=horizon)
                mean_arr = np.asarray(fc.predicted_mean, dtype=float)
                ci_arr = np.asarray(fc.conf_int(alpha=0.20), dtype=float)
        except Exception:
            fallback = self._cold_start_fallback.forecast(user_series, horizon)
            return ForecastResult(
                points=fallback.points,
                total_point_minor=fallback.total_point_minor,
                total_p10_minor=fallback.total_p10_minor,
                total_p50_minor=fallback.total_p50_minor,
                total_p90_minor=fallback.total_p90_minor,
                history_days=history_days,
                low_data_confidence=False,
                model_name=f"{self.model_name}_fallback",
            )

        last_day = days[-1]
        pts: list[ForecastPoint] = []
        for step in range(horizon):
            target_day = last_day + timedelta(days=step + 1)
            raw_p10 = max(0, int(round(float(ci_arr[step, 0]))))
            raw_p50 = max(0, int(round(float(mean_arr[step]))))
            raw_p90 = max(0, int(round(float(ci_arr[step, 1]))))
            p10, p50, p90 = sorted((raw_p10, raw_p50, raw_p90))
            pts.append(
                ForecastPoint(
                    day=target_day,
                    point_minor=p50,
                    p10_minor=p10,
                    p50_minor=p50,
                    p90_minor=p90,
                )
            )

        return ForecastResult(
            points=tuple(pts),
            total_point_minor=sum(p.point_minor for p in pts),
            total_p10_minor=sum(p.p10_minor for p in pts),
            total_p50_minor=sum(p.p50_minor for p in pts),
            total_p90_minor=sum(p.p90_minor for p in pts),
            history_days=history_days,
            low_data_confidence=False,
            model_name=self.model_name,
        )
