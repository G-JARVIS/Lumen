# Model Card: Lumen Spending Forecaster (`lightgbm_quantile`)

## At a glance

<!-- The Model Health page shows these four lists as they are written here. -->

### Intended use
- Estimate total and per-category spending for the next 1 to 90 days, as a likely value with a range.
- Estimate the chance that a budget is exceeded by the end of the month.
- Not financial advice.

### Limitations
- Daily spending is hard to predict: sMAPE 62.34%, and an average error of 0.6565 times that of repeating last week (MASE).
- The range is meant to hold 80% of days; it held 79.5% in the evaluation.
- With fewer than 60 days of history it uses a 28-day average and says that confidence is low.
- Categories with rare payments, such as Travel, are forecast less well.

### Data sources
- Fitted on each user's own history every time a forecast is computed. There is no shared model and no training set.
- Festival, weekend and salary-day effects come from a built-in calendar.

### What is simulated
- The error figures come from 3 simulated users (student, salaried, freelancer) over 210 days, 21 test periods in total.

## Method

- **Model**: `LightGBMForecaster` (3 LightGBM quantile regressors `alpha ∈ {0.10, 0.50, 0.90}` + Conformalized Quantile Regression (CQR) interval calibration on trailing 25% temporal holdout)
- **Fallback / Cold-Start**: `MovingAverageForecaster(window=28)` when user history has fewer than `60` days (`low_data_confidence = true`)
- **Interface**: `Forecaster.forecast(user_series, horizon) -> ForecastResult` (all monetary values in integer minor units `*_minor`, paise)

## Features
- **Calendar**: `day_of_week`, `is_weekend`, `day_of_month`, `is_month_end`, `salary_day_proximity`, `is_salary_window`, `festival_flag` (Indian festival/sale calendar windows)
- **Lag & Rolling**: `lag_1`, `lag_7`, `lag_14`, `lag_28`, `rolling_mean_7`, `rolling_std_7`, `rolling_mean_28`, `rolling_std_28` (computed recursively across the forecast horizon)

## Rolling-Origin Cross-Validation Results
Evaluated across 3 held-out simulator personas (`student=101`, `salaried=202`, `freelancer=303`), `initial_train=90d`, `step=14d`, `horizon=30d` (`21` folds total). See [forecaster_comparison.md](../../ml/reports/forecaster_comparison.md).

| Model | sMAPE (%) | MASE | P10–P90 Coverage | Avg Latency (ms) |
| :--- | :---: | :---: | :---: | :---: |
| `seasonal_naive_7d` | 69.44% | 0.8871 | 84.6% | 6.9 |
| `moving_average_28d` | 64.11% | 0.6873 | 82.1% | 3.5 |
| **`lightgbm_quantile` (Selected)** | **62.34%** | **0.6565** | **79.5%** | 313.2 |
| `sarimax_weekly` | 61.66% | 0.6469 | 94.6% | 527.5 |

Measured 2026-12-13. `sarimax_weekly` is slightly better on sMAPE and MASE, but its range covers 94.6% of days against a target of 80%, and it is slower.

## Intended Use & Limitations
- **Intended Use**: 1–90 day total and per-category expense forecasting + Monte Carlo month-end budget exceedance probability (`GET /api/v1/ml/forecast`, `GET /api/v1/ml/budget-risk`).
- **Limitations**:
  - Users with `< 60` days of history receive `low_data_confidence=true` and baseline moving-average intervals.
  - Sparse categories (e.g. one-off Rent/Travel) have high zero-inflation, which increases sMAPE at category level.
  - Simulator-derived CV metrics are indicative; production accuracy should be monitored per user cohort.
