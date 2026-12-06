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
