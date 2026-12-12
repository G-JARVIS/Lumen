"""LightGBM quantile forecaster with lag, rolling, and Indian calendar features."""

from __future__ import annotations

import hashlib
import json
import warnings
from collections.abc import Sequence
from datetime import timedelta

import lightgbm as lgb
import numpy as np

from ml.models.forecaster.baselines import MovingAverageForecaster, _dense_daily_series
from ml.models.forecaster.features import build_feature_row
from ml.models.forecaster.interface import (
    COLD_START_MIN_DAYS,
    DailySpendPoint,
    ForecastPoint,
    ForecastResult,
)

#: Bump when features, the CQR step or the cold-start rule change: stored forecasts keyed by
#: ``LightGBMForecaster.version`` then stop matching and are recomputed (ADR-0015).
FEATURE_PIPELINE_VERSION = 1


class LightGBMForecaster:
    """Per-series LightGBM quantile regressor (P10/P50/P90) with cold-start fallback."""

    def __init__(
        self,
        *,
        n_estimators: int = 80,
        learning_rate: float = 0.05,
        num_leaves: int = 15,
        min_child_samples: int = 5,
        random_state: int = 42,
    ) -> None:
        self.model_name = "lightgbm_quantile"
        self._n_estimators = n_estimators
        self._learning_rate = learning_rate
        self._num_leaves = num_leaves
        self._min_child_samples = min_child_samples
        self._random_state = random_state
        self._cold_start_fallback = MovingAverageForecaster(window=28)

    @property
    def version(self) -> str:
        """Stable id of this exact configuration: model, feature pipeline and hyperparameters."""
        params = {
            "pipeline": FEATURE_PIPELINE_VERSION,
            "n_estimators": self._n_estimators,
            "learning_rate": self._learning_rate,
            "num_leaves": self._num_leaves,
            "min_child_samples": self._min_child_samples,
            "random_state": self._random_state,
            "cold_start_window": self._cold_start_fallback.window,
            "lightgbm": lgb.__version__,
        }
        digest = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:10]
        return f"{self.model_name}-p{FEATURE_PIPELINE_VERSION}-{digest}"

    def _fit_quantile_model(
        self, x_train: np.ndarray, y_train: np.ndarray, alpha: float
    ) -> lgb.LGBMRegressor:
        model = lgb.LGBMRegressor(
            objective="quantile",
            alpha=alpha,
            n_estimators=self._n_estimators,
            learning_rate=self._learning_rate,
            num_leaves=self._num_leaves,
            min_child_samples=self._min_child_samples,
            subsample=0.8,
            colsample_bytree=0.9,
            random_state=self._random_state,
            verbosity=-1,
            n_jobs=1,
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(x_train, y_train)
        return model

    def forecast(
        self,
        user_series: Sequence[DailySpendPoint],
        horizon: int,
    ) -> ForecastResult:
        days, values = _dense_daily_series(user_series)
        history_days = len(days)

        if history_days < COLD_START_MIN_DAYS:
            fallback = self._cold_start_fallback.forecast(user_series, horizon)
            return ForecastResult(
                points=fallback.points,
                total_point_minor=fallback.total_point_minor,
                total_p10_minor=fallback.total_p10_minor,
                total_p50_minor=fallback.total_p50_minor,
                total_p90_minor=fallback.total_p90_minor,
                history_days=history_days,
                low_data_confidence=True,
                model_name=f"{self.model_name}_cold_start",
            )

        warmup = min(28, history_days // 3)
        x_rows: list[list[float]] = []
        y_rows: list[float] = []
        float_vals = [float(v) for v in values]

        for t in range(warmup, history_days):
            x_rows.append(build_feature_row(days[t], float_vals[:t]))
            y_rows.append(float_vals[t])

        x_train = np.asarray(x_rows, dtype=float)
        y_train = np.asarray(y_rows, dtype=float)

        if float(np.std(y_train)) < 1e-6:
            fallback = self._cold_start_fallback.forecast(user_series, horizon)
            return ForecastResult(
                points=fallback.points,
                total_point_minor=fallback.total_point_minor,
                total_p10_minor=fallback.total_p10_minor,
                total_p50_minor=fallback.total_p50_minor,
                total_p90_minor=fallback.total_p90_minor,
                history_days=history_days,
                low_data_confidence=False,
                model_name=self.model_name,
            )

        q10_model = self._fit_quantile_model(x_train, y_train, 0.10)
        q50_model = self._fit_quantile_model(x_train, y_train, 0.50)
        q90_model = self._fit_quantile_model(x_train, y_train, 0.90)

        # Conformalized Quantile Regression (CQR) pad on trailing 25% temporal holdout
        cqr_pad = 0.0
        split_idx = int(len(x_train) * 0.75)
        if split_idx >= 20 and len(x_train) - split_idx >= 10:
            cqr_q10 = self._fit_quantile_model(x_train[:split_idx], y_train[:split_idx], 0.10)
            cqr_q90 = self._fit_quantile_model(x_train[:split_idx], y_train[:split_idx], 0.90)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                pred_lo = cqr_q10.predict(x_train[split_idx:])
                pred_hi = cqr_q90.predict(x_train[split_idx:])
            y_cal = y_train[split_idx:]
            scores = np.maximum(pred_lo - y_cal, y_cal - pred_hi)
            cqr_pad = max(0.0, float(np.quantile(scores, 0.80)))

        sim_history = list(float_vals)
        last_day = days[-1]
        pts: list[ForecastPoint] = []

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for step in range(1, horizon + 1):
                target_day = last_day + timedelta(days=step)
                feat = np.asarray([build_feature_row(target_day, sim_history)], dtype=float)
                raw_p10 = max(0, int(round(float(q10_model.predict(feat)[0]) - cqr_pad)))
                raw_p50 = max(0, int(round(float(q50_model.predict(feat)[0]))))
                raw_p90 = max(0, int(round(float(q90_model.predict(feat)[0]) + cqr_pad)))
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
                sim_history.append(float(p50))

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
