# Model Card: Lumen Transaction Anomaly Detector (**Synthetic Only**)

- **Selected Method**: `Frugal Union` (`RobustZScoreDetector` + `DuplicateChargeDetector` + `VelocityBurstDetector`), chosen over `Full Union` (`+ IsolationForest`) by the frugal rule because `Frugal Union` (`PR-AUC = 0.3562`, 95% CI `0.2926–0.4245`) is within the 95% user-bootstrap CI of `Full Union` (`0.3749`, 95% CI `0.3126–0.4424`).
- **Config Version**: `ml/config/anomaly_thresholds.yaml` v`1.0` (`zscore_threshold=11.23`, `velocity_threshold=3.0`, `daily_alert_cap_per_user=2`, `min_merchant_txns=5`, `cold_start_min_category_txns=20`).
- **Baselines & Cold Start**: Uses per-user per-merchant median/MAD when the user has `>= 5` transactions at that merchant, falling back to per-user per-category median/MAD, and finally to global category priors (`low_confidence = true`) when `< 20` category transactions exist.
- **Explainability**: Every alert carries a specific reason from a named signal (`amount ratio`, `velocity`, `duplicate`, `novelty`, or `unusual hour`). Generic catch-all alerts are suppressed.

## Evaluation Summary (**Synthetic Only**)
- Evaluated on **90 held-out test users** (`30` per persona: `student`, `salaried`, `freelancer`), chronological split (`60d` normal baseline + `30d` evaluation window, **injected prevalence = `2.19%`**):
  - **Frugal Union (`2%` budget)**: `PR-AUC = 0.3562` (95% CI `0.2926–0.4245`), `Event Recall = 67.7%`, `Macro Event Recall = 73.1%`, **`FP / user / month = 1.93`** (target `<= 3.0`).
  - **Frugal Union (Native thresholds)**: `Event Recall = 67.1%`, `Macro Event Recall = 72.5%`, **`FP / user / month = 1.62`**.
- **Not Reliably Detected**: `odd_hour` (`2.4%` event recall in `Full Union`, `0.0%` in `Frugal Union`, `< 30%`) is **not reliably detected** and is **excluded from user-facing claims**.

## Known Limitations
- **Synthetic only**: All simulator metrics are synthetic; no real-world user-labelled anomaly dataset exists in this repository.
- **Partly by construction**: Burst (`100%`) and duplicate (`100%`) recall reflect deterministic rule alignment with the simulator's injected patterns.
- **Prevalence & transferability**: Injected anomaly prevalence (`2.19%`) is higher than typical real-world prevalence; **`FP / user / month` (`1.62–1.93`) is the most transferable metric** for product alert fatigue.
- **Credit-card benchmark**: The Kaggle `creditcard.csv` benchmark (`IsolationForest PR-AUC = 0.0282` vs `LogisticRegression = 0.7683`) uses anonymised PCA features (`V1–V28`) and serves only as a general reference.
