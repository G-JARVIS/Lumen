# Anomaly Detection Comparison (**Synthetic Only** + Credit-Card Benchmark)

> **Synthetic-Only Notice**: All simulator metrics below are **synthetic only** (`90` held-out test users = `30` per persona across `student`, `salaried`, `freelancer`; `60d` normal baseline + `30d` time-split eval; **anomaly prevalence = 2.19%**).
> **Thresholds (Validation-Tuned Only)**: `zscore_threshold=11.23`, `isolation_forest_threshold=0.6055`, `velocity_threshold=3.0`, `daily_alert_cap_per_user=2`.
> **Precision@k definition**: Top `k` (`1%` or `2%`) of transactions per user-month ranked by anomaly score.
> **Frugal Rule Check**: Compare `e. Frugal Union (Z + Dup + Vel)` vs `f. Full Union (Z + IF + Dup + Vel)` — if `f` is within the 95% user-bootstrap CI of `e`, the simpler frugal subset is preferred.

## 1. Equal-Budget Comparison at **2% Flag Rate** (Synthetic Only, Prevalence = 2.19%)

| Method | PR-AUC (95% User-Bootstrap CI) | Flag Rate | P@2% | Row Recall | Event Recall | Macro Event Recall | FP / User / Month |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `a. Robust Z-Score (Median/MAD)` | 0.0926 (0.0630–0.1357) | 2.21% | 16.4% | 17.7% | 31.0% | 35.6% | 2.56 |
| `b. Isolation Forest (Engineered)` | 0.2636 (0.2110–0.3172) | 1.76% | 19.4% | 23.8% | 35.4% | 36.3% | 1.74 |
| `c. Duplicate Charge Rule` | 0.0925 (0.0624–0.1251) | 0.16% | 7.5% | 7.2% | 12.7% | 20.0% | 0.00 |
| `d. Velocity Burst Detector` | 0.3145 (0.2546–0.3621) | 4.27% | 28.2% | 48.0% | 33.5% | 32.0% | 4.52 |
| `e. Frugal Union (Z + Dup + Vel)` | 0.3562 (0.2926–0.4245) | 2.54% | 38.8% | 53.1% | 67.7% | 73.1% | 1.93 |
| `f. Full Union (Z + IF + Dup + Vel)` | 0.3749 (0.3126–0.4424) | 2.67% | 38.3% | 54.9% | 69.6% | 75.5% | 2.07 |

## 2. Equal-Budget Comparison at **1% Flag Rate** (Synthetic Only, Prevalence = 2.19%)

| Method | Flag Rate | P@1% | Row Recall | Event Recall | Macro Event Recall | FP / User / Month |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `a. Robust Z-Score (Median/MAD)` | 1.29% | 21.7% | 16.2% | 28.5% | 32.5% | 1.31 |
| `b. Isolation Forest (Engineered)` | 0.76% | 21.7% | 13.7% | 19.6% | 23.2% | 0.64 |
| `c. Duplicate Charge Rule` | 0.16% | 11.1% | 7.2% | 12.7% | 20.0% | 0.00 |
| `d. Velocity Burst Detector` | 1.83% | 33.9% | 30.7% | 27.2% | 22.0% | 1.62 |
| `e. Frugal Union (Z + Dup + Vel)` | 1.30% | 42.8% | 35.4% | 61.4% | 66.8% | 0.73 |
| `f. Full Union (Z + IF + Dup + Vel)` | 1.30% | 42.8% | 35.4% | 61.4% | 66.8% | 0.73 |

## 3. Event-Level Recall by Anomaly Type with Wilson 95% CIs (Native Union Thresholds)

| Anomaly Type | Seen in Train? | Events | Z-Score | Isolation Forest | Duplicate Rule | Velocity Burst | Frugal Union | Full Union |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `amount_spike` | Yes | 32 | 75.0% (58–87%) | 3.1% (1–16%) | 0.0% (0–11%) | 0.0% (0–11%) | 75.0% (58–87%) | 75.0% (58–87%) |
| `odd_hour` | Yes | 41 | 0.0% (0–9%) | 2.4% (0–13%) | 0.0% (0–9%) | 0.0% (0–9%) | 0.0% (0–9%) | 2.4% (0–13%) |
| `new_merchant_large` | No (Unseen) | 24 | 87.5% (69–96%) | 95.8% (80–99%) | 0.0% (0–14%) | 0.0% (0–14%) | 87.5% (69–96%) | 100.0% (86–100%) |
| `duplicate_charge` | No (Unseen) | 20 | 0.0% (0–16%) | 0.0% (0–16%) | 100.0% (84–100%) | 5.0% (1–24%) | 100.0% (84–100%) | 100.0% (84–100%) |
| `burst_small` | No (Unseen) | 41 | 0.0% (0–9%) | 12.2% (5–26%) | 0.0% (0–9%) | 100.0% (91–100%) | 100.0% (91–100%) | 100.0% (91–100%) |

## 4. Ten Held-Out Explanation Examples (True Positives & False Positives)

- `[TP:burst_small]` user=`student_1` amt=`₹295` merch=`swiggy` hour=`19:32` -> **3 transactions in 60 minutes (swiggy); 3 transactions in 60 minutes**
- `[TP:burst_small]` user=`student_1` amt=`₹168` merch=`swiggy` hour=`19:36` -> **4 transactions in 60 minutes (swiggy); 4 transactions in 60 minutes**
- `[TP:burst_small]` user=`student_1` amt=`₹197` merch=`rapido` hour=`12:22` -> **3 transactions in 60 minutes (rapido); 3 transactions in 60 minutes**
- `[TP:burst_small]` user=`student_1` amt=`₹218` merch=`rapido` hour=`12:26` -> **4 transactions in 60 minutes (rapido); 4 transactions in 60 minutes**
- `[TP:amount_spike]` user=`student_2` amt=`₹4,022` merch=`zomato` hour=`20:00` -> **16.3x your usual Food & Dining spend**
- `[TP:amount_spike]` user=`student_3` amt=`₹6,735` merch=`blinkit` hour=`21:36` -> **13.8x your usual Groceries spend**
- `[TP:burst_small]` user=`student_4` amt=`₹364` merch=`rapido` hour=`17:32` -> **3 transactions in 60 minutes (rapido); 3 transactions in 60 minutes**
- `[FP]` user=`student_0` amt=`₹10,828` merch=`rent` hour=`11:47` -> **unusual combination of amount, timing, and category**
- `[FP]` user=`student_1` amt=`₹2,268` merch=`indianoil` hour=`06:50` -> **20.1x your usual Transport spend; unusual hour for you (06:50)**
- `[FP]` user=`student_1` amt=`₹447` merch=`uber` hour=`19:51` -> **5 transactions in 60 minutes (uber); 3.9x your usual Transport spend**

## 5. General Benchmark (`ml/data/raw/creditcard/creditcard.csv`, Time-Split 70/30, Prevalence = 0.126%)

| Model | PR-AUC | Recall @ 50% Precision | Recall @ 80% Precision | Notes |
| :--- | :---: | :---: | :---: | :--- |
| `Isolation Forest (Unsupervised)` | 0.0282 | not reachable | not reachable | Normal train rows only; PCA V1-V28 + Amount |
| `Logistic Regression (Supervised baseline)` | 0.7683 | 79.6% | 75.9% | Supervised reference on PCA features |
