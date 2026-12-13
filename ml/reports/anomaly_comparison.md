# Anomaly Detection Comparison (**Synthetic Only** + Credit-Card Benchmark)

> **Synthetic-Only Notice**: All simulator metrics below are **synthetic only** (`90` held-out test users = `30` per persona across `student`, `salaried`, `freelancer`; `60d` normal baseline + `30d` time-split eval; **anomaly prevalence = 2.19%**).
> **Thresholds**: committed ml/config/anomaly_thresholds.yaml (no re-tuning) — `zscore_threshold=11.23` (tuned on validation users), `isolation_forest_threshold=0.6055`, `velocity_threshold=3.0`, `min_merchant_txns=5`, `cold_start_min_category_txns=20`, `daily_alert_cap_per_user=2`.
> **Precision@k definition**: Top `k` (`1%` or `2%`) of transactions per user-month ranked by anomaly score.
> **Frugal Rule Check**: Compare `e. Frugal Union (Z + Dup + Vel)` vs `f. Full Union (Z + IF + Dup + Vel)` — if `f` is within the 95% user-bootstrap CI of `e`, the simpler frugal subset is preferred.

## 1. Equal-Budget Comparison at **2% Flag Rate** (Synthetic Only, Prevalence = 2.19%)

| Method | PR-AUC (95% User-Bootstrap CI) | Flag Rate | P@2% | Row Recall | Event Recall | Macro Event Recall | FP / User / Month |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `a. Robust Z-Score (Median/MAD)` | 0.1773 (0.1242–0.2480) | 2.34% | 18.1% | 21.3% | 31.0% | 31.2% | 2.63 |
| `b. Isolation Forest (Engineered)` | 0.2636 (0.2110–0.3172) | 1.76% | 19.4% | 23.8% | 35.4% | 36.3% | 1.74 |
| `c. Duplicate Charge Rule` | 0.0537 (0.0357–0.0760) | 0.07% | 3.7% | 3.2% | 5.7% | 9.0% | 0.00 |
| `d. Velocity Burst Detector` | 0.3145 (0.2546–0.3621) | 4.27% | 28.2% | 48.0% | 33.5% | 32.0% | 4.52 |
| `e. Frugal Union (Z + Dup + Vel)` | 0.4724 (0.4211–0.5289) | 4.71% | 41.4% | 62.8% | 58.9% | 58.8% | 4.69 |
| `f. Full Union (Z + IF + Dup + Vel)` | 0.5195 (0.4703–0.5685) | 2.17% | 42.2% | 54.9% | 69.6% | 71.5% | 1.37 |

## 2. Equal-Budget Comparison at **1% Flag Rate** (Synthetic Only, Prevalence = 2.19%)

| Method | Flag Rate | P@1% | Row Recall | Event Recall | Macro Event Recall | FP / User / Month |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `a. Robust Z-Score (Median/MAD)` | 1.07% | 23.3% | 17.7% | 29.1% | 29.8% | 0.96 |
| `b. Isolation Forest (Engineered)` | 0.76% | 21.7% | 13.7% | 19.6% | 23.2% | 0.64 |
| `c. Duplicate Charge Rule` | 0.07% | 5.6% | 3.2% | 5.7% | 9.0% | 0.00 |
| `d. Velocity Burst Detector` | 1.83% | 33.9% | 30.7% | 27.2% | 22.0% | 1.62 |
| `e. Frugal Union (Z + Dup + Vel)` | 2.32% | 46.7% | 48.0% | 57.0% | 55.8% | 1.78 |
| `f. Full Union (Z + IF + Dup + Vel)` | 1.18% | 51.7% | 39.0% | 66.5% | 68.2% | 0.46 |

## 3. At Production (Committed) Thresholds — Flag Rate, Recall, FP / User / Month

| Method | Flag Rate | Row Recall | Event Recall (Wilson 95% CI) | Macro Event Recall | FP / User / Month |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `a. Robust Z-Score (Median/MAD)` | 0.37% | 14.1% | 24.7% (18.6–32.0%) | 25.8% | 0.09 |
| `b. Isolation Forest (Engineered)` | 0.42% | 11.2% | 18.4% (13.1–25.1%) | 22.1% | 0.24 |
| `c. Duplicate Charge Rule` | 0.07% | 3.2% | 5.7% (3.0–10.5%) | 9.0% | 0.00 |
| `d. Velocity Burst Detector` | 0.87% | 29.6% | 26.6% (20.3–34.0%) | 21.0% | 0.31 |
| `e. Frugal Union (Z + Dup + Vel)` | 1.31% | 46.9% | 57.0% (49.2–64.4%) | 55.8% | 0.40 |
| `f. Full Union (Z + IF + Dup + Vel)` | 1.62% | 53.1% | 67.7% (60.1–74.5%) | 69.7% | 0.64 |

## 4. Event-Level Recall by Anomaly Type with Wilson 95% CIs (Production Thresholds)

| Anomaly Type | Seen in Train? | Events | Z-Score | Isolation Forest | Duplicate Rule | Velocity Burst | Frugal Union | Full Union |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `amount_spike` | Yes | 32 | 100.0% (89–100%) | 0.0% (0–11%) | 0.0% (0–11%) | 0.0% (0–11%) | 100.0% (89–100%) | 100.0% (89–100%) |
| `odd_hour` | Yes | 41 | 0.0% (0–9%) | 2.4% (0–13%) | 0.0% (0–9%) | 0.0% (0–9%) | 0.0% (0–9%) | 2.4% (0–13%) |
| `new_merchant_large` | No (Unseen) | 24 | 29.2% (15–49%) | 95.8% (80–99%) | 0.0% (0–14%) | 0.0% (0–14%) | 29.2% (15–49%) | 95.8% (80–99%) |
| `duplicate_charge` | No (Unseen) | 20 | 0.0% (0–16%) | 0.0% (0–16%) | 45.0% (26–66%) | 5.0% (1–24%) | 50.0% (30–70%) | 50.0% (30–70%) |
| `burst_small` | No (Unseen) | 41 | 0.0% (0–9%) | 12.2% (5–26%) | 0.0% (0–9%) | 100.0% (91–100%) | 100.0% (91–100%) | 100.0% (91–100%) |

**Not reliably detected in production (Frugal Union): `odd_hour` (0.0%, 95% CI 0–9%, 41 events); `new_merchant_large` (29.2%, 95% CI 15–49%, 24 events).**

## 5. Ten Held-Out Explanation Examples (True Positives & False Positives)

- `[TP:burst_small]` user=`student_1` amt=`₹295` merch=`swiggy` hour=`19:32` -> **Unusually many transactions: 3 in 60 minutes (swiggy); Unusually many transactions: 3 in 60 minutes**
- `[TP:burst_small]` user=`student_1` amt=`₹168` merch=`swiggy` hour=`19:36` -> **Unusually many transactions: 4 in 60 minutes (swiggy); Unusually many transactions: 4 in 60 minutes**
- `[TP:amount_spike]` user=`student_1` amt=`₹1,023` merch=`rapido` hour=`10:05` -> **13.1x your usual rapido spend; 7.7x your usual Transport spend**
- `[TP:burst_small]` user=`student_1` amt=`₹197` merch=`rapido` hour=`12:22` -> **Unusually many transactions: 3 in 60 minutes (rapido); Unusually many transactions: 3 in 60 minutes**
- `[TP:burst_small]` user=`student_1` amt=`₹218` merch=`rapido` hour=`12:26` -> **Unusually many transactions: 4 in 60 minutes (rapido); Unusually many transactions: 4 in 60 minutes**
- `[TP:amount_spike]` user=`student_2` amt=`₹4,022` merch=`zomato` hour=`20:00` -> **10.2x your usual zomato spend; 16.3x your usual Food & Dining spend**
- `[TP:amount_spike]` user=`student_3` amt=`₹6,735` merch=`blinkit` hour=`21:36` -> **14.7x your usual blinkit spend; 13.8x your usual Groceries spend**
- `[FP]` user=`student_1` amt=`₹2,268` merch=`indianoil` hour=`06:50` -> **2.5x your usual indianoil spend; 20.1x your usual Transport spend; unusual hour for you (06:50)**
- `[FP]` user=`student_1` amt=`₹447` merch=`uber` hour=`19:51` -> **Unusually many transactions: 5 in 60 minutes (uber); 3.9x your usual Transport spend**
- `[FP]` user=`student_3` amt=`₹143` merch=`rapido` hour=`09:00` -> **Unusually many transactions: 4 in 60 minutes (rapido); unusual hour for you (09:00)**

## 6. General Benchmark (`ml/data/raw/creditcard/creditcard.csv`, Time-Split 70/30, Prevalence = 0.126%)

| Model | PR-AUC | Recall @ 50% Precision | Recall @ 80% Precision | Notes |
| :--- | :---: | :---: | :---: | :--- |
| `Isolation Forest (Unsupervised)` | 0.0282 | not reachable | not reachable | Normal train rows only; PCA V1-V28 + Amount |
| `Logistic Regression (Supervised baseline)` | 0.7683 | 79.6% | 75.9% | Supervised reference on PCA features |
