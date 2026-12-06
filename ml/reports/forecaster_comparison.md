# Forecaster Model Comparison (Rolling-Origin Time-Series CV)

- **Evaluation**: Rolling-origin CV (`initial_train=90d`, `step=14d`, `horizon=30d`, `7 folds/persona = 21 folds` across held-out simulator seeds `student=101`, `salaried=202`, `freelancer=303`).
- **Target Interval Coverage (P10–P90)**: `80.0%`.

## Overall (Mean Across 3 Personas, Total Daily Expense)

| Model | sMAPE (%) | MASE | P10–P90 Coverage | Avg Latency (ms) |
| :--- | :---: | :---: | :---: | :---: |
| `seasonal_naive_7d` | 70.86% | 0.6891 | 87.8% | 3.0 |
| `moving_average_28d` | 76.58% | 0.6376 | 82.4% | 1.9 |
| `lightgbm_quantile` | 69.66% | 0.5674 | 81.6% | 165.8 |
| `sarimax_weekly` | 81.46% | 0.7183 | 95.6% | 412.5 |

## Per-Persona Breakdown

| Persona | Model | sMAPE (%) | MASE | P10–P90 Coverage |
| :--- | :--- | :---: | :---: | :---: |
| `student` | `seasonal_naive_7d` | 62.07% | 0.5491 | 94.3% |
| `salaried` | `seasonal_naive_7d` | 78.48% | 0.9582 | 82.4% |
| `freelancer` | `seasonal_naive_7d` | 72.03% | 0.5600 | 86.7% |
| `student` | `moving_average_28d` | 63.28% | 0.5680 | 94.3% |
| `salaried` | `moving_average_28d` | 95.75% | 0.7911 | 70.5% |
| `freelancer` | `moving_average_28d` | 70.72% | 0.5539 | 82.4% |
| `student` | `lightgbm_quantile` | 60.85% | 0.5384 | 81.0% |
| `salaried` | `lightgbm_quantile` | 84.47% | 0.6931 | 83.3% |
| `freelancer` | `lightgbm_quantile` | 63.66% | 0.4707 | 80.5% |
| `student` | `sarimax_weekly` | 58.72% | 0.5169 | 96.2% |
| `salaried` | `sarimax_weekly` | 113.81% | 1.0808 | 94.8% |
| `freelancer` | `sarimax_weekly` | 71.84% | 0.5573 | 95.7% |

## Per-Category Breakdown (`salaried` persona)

| Category | Model | sMAPE (%) | MASE | P10–P90 Coverage |
| :--- | :--- | :---: | :---: | :---: |
| Food & Dining | `seasonal_naive_7d` | 100.64% | 0.9297 | 83.8% |
| Food & Dining | `moving_average_28d` | 79.90% | 0.8254 | 71.4% |
| Food & Dining | `lightgbm_quantile` | 82.68% | 0.7674 | 73.3% |
| Food & Dining | `sarimax_weekly` | 76.67% | 0.7320 | 90.0% |
| Groceries | `seasonal_naive_7d` | 117.96% | 0.8837 | 86.7% |
| Groceries | `moving_average_28d` | 107.79% | 0.7220 | 86.2% |
| Groceries | `lightgbm_quantile` | 115.10% | 0.7671 | 88.6% |
| Groceries | `sarimax_weekly` | 112.50% | 0.7185 | 91.0% |
| Transport | `seasonal_naive_7d` | 135.04% | 0.7508 | 80.0% |
| Transport | `moving_average_28d` | 124.84% | 0.6215 | 80.5% |
| Transport | `lightgbm_quantile` | 126.38% | 0.5007 | 88.6% |
| Transport | `sarimax_weekly` | 129.44% | 0.7242 | 98.6% |
