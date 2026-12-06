# ADR-0008: Anomaly Detection (Frugal Union) & Recurring Payment Detection

- **Status**: Accepted
- **Date**: 2026-12-06
- **Phase**: Phase 8 — Anomaly Detection, Recurring Detection & Insights API

## Context
Lumen needs real-time transaction anomaly alerts (with low alert fatigue and human-readable explanations) and recurring payment/subscription detection integrated into the `TransactionCreated` event pipeline.

## Anomaly Detection Evaluation (**Synthetic Only**)
Evaluated on **90 held-out test users** (`30` per persona: `student`, `salaried`, `freelancer`; `60d` normal baseline + `30d` time-split eval; injected prevalence `2.19%`) with thresholds tuned on `30` separate validation users (`ml/reports/anomaly_comparison.md`):
- `a. Robust Z-Score (Median/MAD)`: PR-AUC `0.0926` (CI `0.0630–0.1357`), Event Recall `31.0%`, `FP/user/mo = 2.56`
- `b. Isolation Forest (Engineered)`: PR-AUC `0.2636` (CI `0.2110–0.3172`), Event Recall `35.4%`, `FP/user/mo = 1.74`
- `c. Duplicate Charge Rule`: PR-AUC `0.0925` (CI `0.0624–0.1251`), Event Recall `12.7%`, `FP/user/mo = 0.00`
- `d. Velocity Burst Detector`: PR-AUC `0.3145` (CI `0.2546–0.3621`), Event Recall `33.5%`, `FP/user/mo = 4.52`
- `e. Frugal Union (Z + Dup + Vel)`: PR-AUC `0.3562` (CI `0.2926–0.4245`), Event Recall `67.7%` (2% budget) / `67.1%` (native), `FP/user/mo = 1.93` (2% budget) / `1.62` (native)
- `f. Full Union (Z + IF + Dup + Vel)`: PR-AUC `0.3749` (CI `0.3126–0.4424`), Event Recall `69.6%`, `FP/user/mo = 2.07`

## Decisions
1. **Frugal Selection — `Frugal Union (Z-Score + Duplicate Rule + Velocity Burst)`**:
   - By the frugal rule, `Frugal Union` (`PR-AUC = 0.3562`, 95% CI `0.2926–0.4245`) is within the 95% user-bootstrap CI of `Full Union` (`0.3749`, 95% CI `0.3126–0.4424`) and achieves `FP/user/month = 1.62–1.93` (below the `3.0` target) without needing `IsolationForest` model serialization/fitting in production.
2. **Per-Merchant + Cold-Start Baselines**:
   - `RobustZScoreDetector` uses per-user per-merchant median/MAD when `>= 5` transactions exist for that merchant, falling back to per-category median/MAD and then global category priors (`low_confidence = true`) when `< 20` category transactions exist.
   - Generic catch-all reasons are disabled; every alert carries a specific named signal reason. `odd_hour` (`0–2.4%` recall) is marked **not reliably detected** and excluded from user-facing claims.
3. **Algorithmic Recurring Payment Detection**:
   - `RecurringDetector` groups by canonical `merchant_norm`, filters out frequent non-recurring merchants (`median_gap < 4.0d`), supports `weekly`/`monthly`/`quarterly`/`yearly` (`min_occurrences = 2` for yearly with `<= 5%` CV; `3` for others), and handles price changes, missed months, and variable utility bills.
   - Confirmed/high-confidence recurring bills suppress normal amount-based anomaly alerts unless the amount deviates by `> 25%` or the date is off-cycle.
4. **Versioned Configs, Idempotency & Feedback**:
   - Thresholds and caps live in `ml/config/anomaly_thresholds.yaml` (v`1.0`) and `ml/config/recurring_thresholds.yaml` (v`1.0`); `config_version` is recorded in every stored `Insight`.
   - `insights` enforces `(user_id, txn_id, type)` uniqueness, per-user `daily_alert_cap_per_user = 2`, per-user dismissed-type down-weighting, and suppression of rejected recurring merchants.

## Consequences & Limitations
- Synthetic anomaly prevalence (`2.19%`) is higher than real-world prevalence; `FP/user/month` is the primary transferable product metric.
- `MoneyData` real-data recurring validation is deferred (`ml/data/raw/moneydata/` not present).
