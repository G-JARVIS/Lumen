# Model Card: Lumen Transaction Anomaly Detector (**Synthetic Only**)

## At a glance

<!-- The Model Health page shows these four lists as they are written here. -->

### Intended use
- Point out transactions worth a second look: an unusual amount, a duplicate charge, or a burst of payments.
- Give the reason with every alert, and raise at most 2 alerts per user per day.
- Not a fraud detector: it never blocks a payment.

### Limitations
- It finds 57.0% of injected anomalies (95% interval 49.2 to 64.4%).
- It does not detect payments at an unusual hour (0 of 41 events) and finds 29.2% of large payments to a new merchant.
- With little history it falls back to fixed category averages, so early alerts are less reliable.

### Data sources
- No training data: robust statistics on the user's own history, plus two rules.
- Thresholds were tuned on simulated validation users and measured on 90 other simulated users.
- The public credit-card fraud set was used only as a general benchmark; nothing from it is in the product.

### What is simulated
- Every figure on this card: the users, their spending and the anomalies.
- Anomalies make up 2.19% of the simulated transactions, more than in real accounts.
- Bursts and duplicates are injected in the pattern the rules look for, so their recall is optimistic.

## Method

- **Selected Method**: `Frugal Union` (`RobustZScoreDetector` + `DuplicateChargeDetector` + `VelocityBurstDetector`). It is simpler than `Full Union` (`+ IsolationForest`), and raises fewer false alerts at the committed thresholds (`0.40` against `0.64` per user and month). `Full Union` finds more events (`67.7%` against `57.0%`).
- **Config Version**: `ml/config/anomaly_thresholds.yaml` v`1.0` (`zscore_threshold=11.23`, `velocity_threshold=3.0`, `daily_alert_cap_per_user=2`, `min_merchant_txns=5`, `cold_start_min_category_txns=20`).
- **Baselines & Cold Start**: Uses per-user per-merchant median/MAD when the user has `>= 5` transactions at that merchant, falling back to per-user per-category median/MAD, and finally to global category priors (`low_confidence = true`) when `< 20` category transactions exist.
- **Explainability**: Every alert carries a specific reason from a named signal (`amount ratio`, `velocity`, `duplicate`, `novelty`, or `unusual hour`). Generic catch-all alerts are suppressed.

## Evaluation Summary (**Synthetic Only**)
- Re-measured on 2026-12-13 at the committed thresholds, with the same result.
- Evaluated on **90 held-out test users** (`30` per persona: `student`, `salaried`, `freelancer`), chronological split (`60d` normal baseline + `30d` evaluation window, **injected prevalence = `2.19%`**):
  - **Frugal Union at the committed thresholds (what the app runs)**: `Event Recall = 57.0%` (95% CI `49.2–64.4%`), `Macro Event Recall = 55.8%`, **`FP / user / month = 0.40`**, `Flag Rate = 1.31%`.
  - **Frugal Union (`2%` budget)**: `PR-AUC = 0.4724` (95% CI `0.4211–0.5289`), `Event Recall = 58.9%`, `FP / user / month = 4.69`.
  - Figures from [anomaly_comparison.md](../reports/anomaly_comparison.md).
- **Not Reliably Detected**: `odd_hour` (`2.4%` event recall in `Full Union`, `0.0%` in `Frugal Union`, `< 30%`) is **not reliably detected** and is **excluded from user-facing claims**.

## Known Limitations
- **Synthetic only**: All simulator metrics are synthetic; no real-world user-labelled anomaly dataset exists in this repository.
- **Partly by construction**: Burst (`100%`) and duplicate (`50%`) recall reflect deterministic rule alignment with the simulator's injected patterns.
- **Prevalence & transferability**: Injected anomaly prevalence (`2.19%`) is higher than typical real-world prevalence; **`FP / user / month` (`0.40`) is the most transferable metric** for product alert fatigue.
- **Credit-card benchmark**: The Kaggle `creditcard.csv` benchmark (`IsolationForest PR-AUC = 0.0282` vs `LogisticRegression = 0.7683`) uses anonymised PCA features (`V1–V28`) and serves only as a general reference.
