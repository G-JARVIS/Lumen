# Lumen Phase Status

## Phase 8 — Anomaly Detection, Recurring Payment Detection & Insights Integration
- **Status**: Verified (Synthetic + Integration + Smoke Gate)
- **Date**: 2026-12-06

### What Was Built
- **Simulator** ([simulator.py](file:///C:/Users/Gandharva/Desktop/Lumen/ml/data/simulator.py)): Extended with 5 labelled anomaly types (`amount_spike`, `odd_hour`, `new_merchant_large`, `duplicate_charge`, `burst_small`) and persona-realistic normal hour weights.
- **Anomaly Detection** ([ml/models/anomaly/](file:///C:/Users/Gandharva/Desktop/Lumen/ml/models/anomaly/__init__.py), [anomaly_thresholds.yaml](file:///C:/Users/Gandharva/Desktop/Lumen/ml/config/anomaly_thresholds.yaml)): `RobustZScoreDetector` (per-merchant `>= 5` / per-category / `< 20` cold-start global prior), `IsolationForestDetector`, `DuplicateChargeDetector`, `VelocityBurstDetector`, and `CombinedAnomalyDetector` (union ranked by calibrated severity; `Frugal Union` selected for production).
- **Recurring Detection** ([ml/models/recurring/](file:///C:/Users/Gandharva/Desktop/Lumen/ml/models/recurring/__init__.py), [recurring_thresholds.yaml](file:///C:/Users/Gandharva/Desktop/Lumen/ml/config/recurring_thresholds.yaml)): Algorithmic detector for `weekly`/`monthly`/`quarterly`/`yearly` (`2` occurrences for yearly, `3` for others), variable bills, missed months, price changes, and anomaly suppression (`should_suppress_amount_anomaly`).
- **API & Persistence** ([0004_insights_and_recurring.py](file:///C:/Users/Gandharva/Desktop/Lumen/apps/api/alembic/versions/0004_insights_and_recurring.py), [insight_service.py](file:///C:/Users/Gandharva/Desktop/Lumen/apps/api/src/lumen_api/services/insight_service.py), [insights.py](file:///C:/Users/Gandharva/Desktop/Lumen/apps/api/src/lumen_api/api/routes/insights.py)): `insights`, `insight_feedback`, `user_anomaly_preferences`, and `recurring_candidates` tables; `TransactionCreated` Celery + inline pipeline with dedupe, daily alert cap, feedback down-weighting, and `GET /api/v1/insights`, `POST /api/v1/insights/{id}/feedback`, `GET /api/v1/recurring/detected`, `POST /api/v1/recurring/{id}/confirm|reject`.

### What Was Verified (Commands & Results)
- `ml/.venv/Scripts/python.exe -m pytest ml/tests -q` -> **78 passed** (including `test_anomaly_detectors.py` and `test_recurring_detector.py`).
- `ml/.venv/Scripts/python.exe -m ml.models.anomaly.evaluate` -> **Synthetic-only** 90 held-out test users: `Frugal Union` `PR-AUC=0.3562 (0.2926–0.4245)`, `Event Recall=67.7%`, `FP/user/month=1.93` (2% budget) / `1.62` (native). Credit-card benchmark (`creditcard.csv`): `IsolationForest PR-AUC=0.0282`, `LogisticRegression PR-AUC=0.7683`.
- `ml/.venv/Scripts/python.exe -m ml.models.recurring.evaluate` -> **Synthetic-only** 30 users: `Precision=98.4%`, `Recall=100.0%`, `Next-Date MAE=0.00 days`.
- `apps/api`: `mypy src` (`0` errors), `ruff check`, `pytest` (all passing including `test_insights_and_recurring.py`).
- Docker Compose 60-day smoke gate (`postgres`, `redis`, `api`, `worker`): verified end-to-end 60-day simulation producing `insights` and `recurring_candidates`.

### Deferred & Known Limitations
- **Real-data validation deferred**: `ml/data/raw/moneydata/` is not present; recurring detection has been validated on synthetic subscriptions only.
- **Synthetic anomaly labels only**: Simulator-injected anomalies (`2.19%` prevalence) are synthetic; `odd_hour` (`0–2.4%` recall) is not reliably detected and is excluded from user-facing claims.

---

## Phase 8b — Alert Gating, Recurring Merchant Filter & Graded Confidence
- **Status**: Verified (unit + synthetic replay + Docker Compose end-to-end); deferred items listed below
- **Date**: 2026-12-09
- **Decision record**: [ADR-0009](adr/ADR-0009-alert-gating-and-graded-recurring-confidence.md)

### What Changed
- **Amount-spike gating** ([zscore.py](../ml/models/anomaly/zscore.py), [combined.py](../ml/models/anomaly/combined.py), [isolation_forest.py](../ml/models/anomaly/isolation_forest.py)): no amount-spike alert for the `Others` category or for baselines below the configured minimum history (`min_merchant_txns=5` merchant / `cold_start_min_category_txns=20` category); such scores are skipped (unflagged, no ratio reason) with `low_confidence=True`. An unreliable z-score no longer inflates union severity, and a duplicate/velocity flag is no longer marked `low_confidence` because amount history is short.
- **Recurring merchant filter** ([detector.py](../ml/models/recurring/detector.py)): narrations whose every token is generic/non-merchant (`bill`, `payment`, `transfer`, `upi`, `neft`, `autopay`, …) or numeric are rejected; specific merchants containing such words (e.g. `bescom bill payment`) are kept.
- **Graded recurring confidence**: `0.30·regularity + 0.20·interval stability (std of gap residuals) + 0.25·amount stability (CV) + 0.25·occurrences (gaps/(gaps+2))`; strictly < 1.0.

### What Was Verified (Commands & Results, measured 2026-12-09)
- `ml/.venv/Scripts/python.exe -m pytest ml/tests -q` -> **101 passed** (new: low-history boundary at `min_merchant_txns`, `Others` never flagged, combined severity/low-confidence, IF reason gating, generic narrations rejected, confidence monotone in occurrences / interval variance / amount stability and < 1.0).
- `ruff check` + `black --check` clean on all touched ML files; `mypy --strict` on `ml/models/anomaly` + `ml/models/recurring`: no new errors (7 pre-existing: missing sklearn/joblib stubs + one `joblib.load` `Any` return).
- `apps/api`: `mypy src` -> 0 errors in 70 files; `ruff check .` -> clean; `REDIS_URL=redis://localhost:6379/15 pytest` -> **40 passed** (incl. `test_insights_and_recurring.py`, isolation tests).
- `ml.models.recurring.evaluate` (**synthetic only**, 30 users): Precision **100.0%** (was 98.4%), Recall **100.0%**, Next-date MAE **0.00 days**.
- **Synthetic insight replay** (12 simulated users = 3 personas × seeds 101/202/303/404, 90 days, production Frugal Union + recurring suppression + daily cap per simulated day, simulator category hints; same script run on `HEAD` and on Phase 8b):

  | | Phase 8 (`HEAD`) | Phase 8b |
  |---|---|---|
  | Insights raised | 89 | **51** |
  | `amount_spike` (matching an injected anomaly / total) | 16 / 62 | 8 / 29 |
  | `recurring_price_change` (matching / total) | 0 / 5 | 0 / 0 |
  | `duplicate_charge` | 7 / 7 | 7 / 7 |
  | `burst_small` | 14 / 15 | 14 / 15 |
  | `amount_spike` on `Others` | 0 | 0 |
  | Insights whose reasons do not name a specific signal | 0 | **0** |

  The 5 Phase 8 price-change alerts were on non-subscriptions (rapido, 1mg, hpcl ×2, dmart) that previously cleared the 0.80 recurring gate via saturated confidence. The 8 lost `amount_spike` true positives were cold-start (low-history) detections — an intended trade-off.
- **Sample of 10 insight reasons** (seeded, stratified by type, from the Phase 8b replay) — every reason names a concrete signal:
  1. `amount_spike` · apple · Shopping · ₹62,004 — "21.9x your usual Shopping spend"
  2. `burst_small` · amazon · ₹301 — "3 transactions in 60 minutes (amazon)"
  3. `duplicate_charge` · amazon · ₹2,135 — "Duplicate charge of ₹2,135 at amazon within 38 min"
  4. `amount_spike` · bpcl · Transport · ₹2,442 — "12.5x your usual Transport spend" *(false positive — fuel, see deferred)*
  5. `burst_small` · amazon · ₹336 — "4 transactions in 60 minutes (amazon)"
  6. `duplicate_charge` · zepto · ₹283 — "Duplicate charge of ₹283 at zepto within 45 min"
  7. `amount_spike` · hpcl · Transport · ₹2,044 — "12.6x your usual Transport spend" *(false positive — fuel)*
  8. `burst_small` · blinkit · ₹389 — "3 transactions in 60 minutes (blinkit)"
  9. `duplicate_charge` · chai point · ₹51 — "Duplicate charge of ₹51 at chai point within 15 min"
  10. `amount_spike` · international merchant 9921 suspicious · Shopping · ₹42,990 — "23.8x your usual Shopping spend"
- **End-to-end (Docker Compose: postgres, redis, api, worker; api/worker restarted on this code)**: register → `POST /api/v1/demo/simulate` (salaried, seed 101, 90 days) -> 439 rows imported; Celery queue drained; `GET /api/v1/insights` -> 2 insights (`burst_small` at swiggy and apollo pharmacy, each "4 transactions in 60 minutes (…)"); `GET /api/v1/recurring/detected` -> 4 candidates (cult.fit, amazon prime, netflix monthly @ 0.855; landlord rent @ 0.7268), no generic merchants.

### Deferred & Known Limitations
- **`odd_hour` recall**: not reliably detected (Phase 8 synthetic eval reported 0–2.4% recall); still excluded from user-facing claims. Not re-measured in 8b.
- **Fuel / rent false-positive recheck**: in the 8b replay, **19 of 21** false-positive `amount_spike` alerts are fuel (hpcl 8, bpcl 6, indianoil 5) scored against a Transport baseline dominated by small ride fares; rent produced 0. Needs a fuel-aware baseline (sub-category or merchant-group) before user-facing launch.
- **MoneyData validation**: `ml/data/raw/moneydata/` still absent; anomaly and recurring detection remain validated on synthetic data only.
- **Phase 6 acceptance run**: still outstanding.
- **Own-data categoriser evaluation**: categoriser not yet evaluated on the user's own labelled transactions.
- **Anomaly evaluation not re-measured for 8b**: `python -m ml.models.anomaly.evaluate` re-tunes `zscore_threshold` from a fixed alert budget and **overwrites** `ml/config/anomaly_thresholds.yaml` (dropping `min_merchant_txns`) and `ml/artifacts/anomaly/iforest_v1.joblib`. Run during 8b it re-tuned 11.23 → 4.72 (budget re-spent once low-confidence scores became zero) and then crashed printing `₹` on a cp1252 console; both files were restored to `HEAD`. Phase 8 Frugal Union metrics therefore predate 8b. Fix the script (write tuned thresholds to a candidate file, UTF-8 output, preserve keys) before re-measuring and deciding on a re-tune.
- **Daily alert cap keyed on wall-clock day**: a 90-day backfill produces at most `daily_alert_cap_per_user` (2) insights, as seen in the end-to-end run.
- **Categorise vs analyse ordering (unverified risk)**: Celery runs `categorize_transaction` and `analyze_transaction_insights` concurrently; a transaction analysed before categorisation is treated as `Others` and, after 8b, never yields an amount-spike alert. Verify ordering or chain the tasks.
- **Pre-existing lint drift**: 11 `apps/api` files fail `black --check` (ingestion/repository modules from earlier phases; not touched in 8b). Host-run API tests need `REDIS_URL` pointing at a reachable Redis (the default `redis://redis:6379` only resolves inside Compose).
