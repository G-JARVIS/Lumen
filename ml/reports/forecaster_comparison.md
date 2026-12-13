# Forecaster Model Comparison (Rolling-Origin Time-Series CV)

- **Evaluation**: Rolling-origin CV (`initial_train=90d`, `step=14d`, `horizon=30d`, `7 folds/persona = 21 folds` across held-out simulator seeds `student=101`, `salaried=202`, `freelancer=303`).
- **Target Interval Coverage (P10–P90)**: `80.0%`.

## Overall (Mean Across 3 Personas, Total Daily Expense)

| Model | sMAPE (%) | MASE | P10–P90 Coverage | Avg Latency (ms) |
| :--- | :---: | :---: | :---: | :---: |
| `seasonal_naive_7d` | 69.44% | 0.8871 | 84.6% | 6.9 |
| `moving_average_28d` | 64.11% | 0.6873 | 82.1% | 3.5 |
| `lightgbm_quantile` | 62.34% | 0.6565 | 79.5% | 313.2 |
| `sarimax_weekly` | 61.66% | 0.6469 | 94.6% | 527.5 |

## Per-Persona Breakdown

| Persona | Model | sMAPE (%) | MASE | P10–P90 Coverage |
| :--- | :--- | :---: | :---: | :---: |
| `student` | `seasonal_naive_7d` | 74.29% | 1.0544 | 86.7% |
| `salaried` | `seasonal_naive_7d` | 65.95% | 0.6476 | 89.5% |
| `freelancer` | `seasonal_naive_7d` | 68.06% | 0.9593 | 77.6% |
| `student` | `moving_average_28d` | 73.19% | 0.9066 | 71.4% |
| `salaried` | `moving_average_28d` | 59.64% | 0.4274 | 93.8% |
| `freelancer` | `moving_average_28d` | 59.50% | 0.7279 | 81.0% |
| `student` | `lightgbm_quantile` | 69.40% | 0.8609 | 79.5% |
| `salaried` | `lightgbm_quantile` | 60.97% | 0.4417 | 82.9% |
| `freelancer` | `lightgbm_quantile` | 56.64% | 0.6669 | 76.2% |
| `student` | `sarimax_weekly` | 68.65% | 0.8214 | 92.9% |
| `salaried` | `sarimax_weekly` | 59.71% | 0.4339 | 96.2% |
| `freelancer` | `sarimax_weekly` | 56.61% | 0.6854 | 94.8% |

## Per-Category Breakdown (`salaried` persona)

| Category | Model | sMAPE (%) | MASE | P10–P90 Coverage |
| :--- | :--- | :---: | :---: | :---: |
| Food & Dining | `seasonal_naive_7d` | 101.41% | 0.9222 | 80.0% |
| Food & Dining | `moving_average_28d` | 85.18% | 0.8121 | 77.6% |
| Food & Dining | `lightgbm_quantile` | 92.71% | 0.7478 | 79.0% |
| Food & Dining | `sarimax_weekly` | 84.18% | 0.7029 | 91.9% |
| Groceries | `seasonal_naive_7d` | 126.71% | 1.1462 | 69.5% |
| Groceries | `moving_average_28d` | 116.78% | 0.9385 | 75.2% |
| Groceries | `lightgbm_quantile` | 118.31% | 0.9295 | 74.8% |
| Groceries | `sarimax_weekly` | 121.63% | 0.9411 | 84.8% |
| Transport | `seasonal_naive_7d` | 132.73% | 0.8925 | 81.0% |
| Transport | `moving_average_28d` | 120.41% | 0.7816 | 82.4% |
| Transport | `lightgbm_quantile` | 128.08% | 0.7800 | 81.0% |
| Transport | `sarimax_weekly` | 128.69% | 0.7861 | 87.6% |
