# ADR-0007: Spending Forecaster & Monte Carlo Budget Risk

- **Status**: Accepted
- **Date**: 2026-12-06
- **Phase**: Phase 7 — Spending Forecaster & Budget Exceedance Risk

## Context
Lumen needs daily total and per-category spending forecasts (`P10/P50/P90` prediction intervals in integer minor units `*_minor`) as well as month-end budget exceedance probabilities.

## Evaluated Models (Rolling-Origin CV)
We compared four models using chronological rolling-origin cross-validation (`initial_train=90d`, `step=14d`, `horizon=30d`, `21` folds across `student`, `salaried`, `freelancer` simulator personas; see `ml/reports/forecaster_comparison.md`):
- `seasonal_naive_7d`: sMAPE `70.86%`, MASE `0.6891`, P10–P90 coverage `87.8%`
- `moving_average_28d`: sMAPE `76.58%`, MASE `0.6376`, P10–P90 coverage `82.4%`
- `lightgbm_quantile` (with CQR): sMAPE `69.66%`, MASE `0.5674`, P10–P90 coverage `81.6%`
- `sarimax_weekly`: sMAPE `81.46%`, MASE `0.7183`, P10–P90 coverage `95.6%`

> **Corrected 2026-12-13.** No committed version of the code reproduces the figures above; they probably came from an earlier simulator. The code, at its first commit and today, gives: `lightgbm_quantile` sMAPE `62.34%`, MASE `0.6565`, coverage `79.5%`; `sarimax_weekly` `61.66%`, `0.6469`, `94.6%`; `moving_average_28d` `64.11%`, `0.6873`, `82.1%`; `seasonal_naive_7d` `69.44%`, `0.8871`, `84.6%`. So SARIMA is slightly ahead on the point forecast. LightGBM keeps the better interval, which the budget risk depends on, and is faster. The choice of model has not been reopened.

## Decisions
1. **Selected Model**: `LightGBMForecaster` using 3 quantile objectives (`alpha ∈ {0.10, 0.50, 0.90}`) with lag/rolling features and Indian calendar features (`day_of_week`, `is_weekend`, `is_month_end`, `salary_day_proximity`, `is_salary_window`, `festival_flag`), calibrated via Conformalized Quantile Regression (CQR) on the trailing 25% temporal holdout (`81.6%` coverage vs `80%` target).
2. **Cold-Start Policy**: Users/series with `< 60` days of history fall back to `MovingAverageForecaster(window=28)` and surface `low_data_confidence = true`.
3. **Integer Minor Units**: All forecast outputs (`point_minor`, `p10_minor`, `p50_minor`, `p90_minor`, `total_*_minor`) and Monte Carlo projections are stored/returned as `int` paise.
4. **Monte Carlo Budget Risk**: `estimate_budget_exceedance` samples `N=2000` trajectories from each category's daily P10/P50/P90 distributions over the remaining days of the month to compute `exceed_probability` and `risk_level`.
5. **Caching & Invalidation** *(superseded by [ADR-0015](ADR-0015-precomputed-forecasts.md): forecasts are precomputed in the worker, and requests never fit a model)*: `GET /api/v1/ml/forecast` and `GET /api/v1/ml/budget-risk` are cached in Redis (`RedisWithFallbackForecastCache`, 1h TTL) and invalidated on `TransactionCreated`, `TransactionUpdated`, `TransactionDeleted`, and async Celery categorization completion.

## Consequences
- `apps/api` adds `lightgbm` to its dependencies; no heavy deep-learning runtime is required.
- All forecast and budget-risk queries are strictly scoped by `user_id`.
