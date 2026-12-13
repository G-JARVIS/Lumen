# ADR-0008: Anomaly Detection (Frugal Union) & Recurring Payment Detection

- **Status**: Accepted
- **Date**: 2026-12-06
- **Phase**: Phase 8 — Anomaly Detection, Recurring Detection & Insights API

## Context
Lumen needs real-time transaction anomaly alerts (with low alert fatigue and human-readable explanations) and recurring payment/subscription detection integrated into the `TransactionCreated` event pipeline.

## Anomaly Detection Evaluation (**Synthetic Only**)
Re-measured on 2026-12-13 at the committed thresholds with `python -m ml.models.anomaly.evaluate`; the result is identical to [anomaly_comparison.md](../../ml/reports/anomaly_comparison.md). It replaces the figures of Phase 8, which came from an earlier configuration. **90 held-out simulated users** (`30` each of `student`, `salaried`, `freelancer`), `60d` of normal history and `30d` of evaluation, anomalies in `2.19%` of rows. Thresholds were tuned on `30` other users.

| Method | PR-AUC (95% CI) | Events found at the committed thresholds (95% CI) | False alerts per user and month |
|---|---|---|---|
| a. Robust Z-Score | 0.1773 (0.1242–0.2480) | 24.7% (18.6–32.0) | 0.09 |
| b. Isolation Forest | 0.2636 (0.2110–0.3172) | 18.4% (13.1–25.1) | 0.24 |
| c. Duplicate Charge Rule | 0.0537 (0.0357–0.0760) | 5.7% (3.0–10.5) | 0.00 |
| d. Velocity Burst | 0.3145 (0.2546–0.3621) | 26.6% (20.3–34.0) | 0.31 |
| **e. Frugal Union (in production)** | **0.4724 (0.4211–0.5289)** | **57.0% (49.2–64.4)** | **0.40** |
| f. Full Union | 0.5195 (0.4703–0.5685) | 67.7% (60.1–74.5) | 0.64 |

By type, in production:

| Type | Events | Found (95% CI) | Verdict |
|---|---|---|---|
| `amount_spike` | 32 | 100% (89–100) | Supported |
| `burst_small` | 41 | 100% (91–100) | Supported; injected in the pattern the rule looks for |
| `duplicate_charge` | 20 | 50.0% (30–70) | Partly |
| `new_merchant_large` | 24 | 29.2% (15–49) | Not reliably detected |
| `odd_hour` | 41 | **0.0% (0–9)** | **Not reliably detected** (2.4% with Full Union) |

## Decisions
1. **Frugal Selection — `Frugal Union (Z-Score + Duplicate Rule + Velocity Burst)`**:
   - Its PR-AUC interval (`0.4211–0.5289`) contains the value of `Full Union` (`0.5195`), it raises fewer false alerts (`0.40` against `0.64`, both below the `3.0` target), and production needs no `IsolationForest` model. The price is recall: `57.0%` against `67.7%`.
2. **Per-Merchant + Cold-Start Baselines**:
   - `RobustZScoreDetector` uses per-user per-merchant median/MAD when `>= 5` transactions exist for that merchant, falling back to per-category median/MAD and then global category priors (`low_confidence = true`) when `< 20` category transactions exist.
   - Generic catch-all reasons are disabled; every alert carries a specific named signal reason. `odd_hour` (0 of 41 events, 95% CI 0–9%) is marked **not reliably detected** and excluded from user-facing claims.
3. **Algorithmic Recurring Payment Detection**:
   - `RecurringDetector` groups by canonical `merchant_norm`, filters out frequent non-recurring merchants (`median_gap < 4.0d`), supports `weekly`/`monthly`/`quarterly`/`yearly` (`min_occurrences = 2` for yearly with `<= 5%` CV; `3` for others), and handles price changes, missed months, and variable utility bills.
   - Confirmed/high-confidence recurring bills suppress normal amount-based anomaly alerts unless the amount deviates by `> 25%` or the date is off-cycle.
4. **Versioned Configs, Idempotency & Feedback**:
   - Thresholds and caps live in `ml/config/anomaly_thresholds.yaml` (v`1.0`) and `ml/config/recurring_thresholds.yaml` (v`1.0`); `config_version` is recorded in every stored `Insight`.
   - `insights` enforces `(user_id, txn_id, type)` uniqueness, per-user `daily_alert_cap_per_user = 2`, per-user dismissed-type down-weighting, and suppression of rejected recurring merchants.

## Consequences & Limitations
- Synthetic anomaly prevalence (`2.19%`) is higher than real-world prevalence; `FP/user/month` is the primary transferable product metric.
- `MoneyData` real-data recurring validation is deferred (`ml/data/raw/moneydata/` not present).
