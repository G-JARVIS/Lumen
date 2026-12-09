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

## Phase 8c — Cleanup Before Frontend (alert cap, pipeline order, eval safety, re-measure, false alarms, hermetic tests, formatting, git)
- **Status**: Verified (unit + integration + synthetic eval/replay + Docker Compose end-to-end); deferred items listed below
- **Date**: 2026-12-09
- **Decision record**: [ADR-0010](adr/ADR-0010-pipeline-ordering-event-day-cap-and-eval-safety.md)

### Phase gates (measured 2026-12-09, at the final code commit)
- `apps/api`:
  - `ruff check .` -> clean;
  - `black --check .` -> 97 files unchanged;
  - `mypy src` -> 0 issues (70 files);
  - `mypy --strict src/lumen_api/domain src/lumen_api/services` -> 0 issues (24 files);
  - `pytest` with `REDIS_URL` unset -> **51 passed**.
- `ml`:
  - `pytest tests` -> **117 passed**;
  - `mypy --strict models/anomaly models/recurring` -> 0 issues;
  - `black --check .` -> 60 files unchanged;
  - `ruff check .` -> 82 old errors (see deferred).
- One run of the ML suite showed 1 failure: `test_eval_output_safety`, which hashes `ml/reports/anomaly_comparison.md`. That file was being replaced by hand during the run. The rerun passed 117/117 twice.
- `apps/web` was not touched in 8c, and its gates were not re-run.

### Item 4 — Phase 8 anomaly evaluation re-measured (**synthetic only**, measured 2026-12-09)
- Command: `ml/.venv/Scripts/python.exe -m ml.models.anomaly.evaluate` (no `--retune`, no `--promote`) at commit `5ed7fc0`; 12 min 32 s; exit 0. Outputs went to `ml/artifacts/_scratch/anomaly_eval/`; the report was then copied to [ml/reports/anomaly_comparison.md](../ml/reports/anomaly_comparison.md).
- **Thresholds unchanged**: `sha256sum -c` on `ml/config/anomaly_thresholds.yaml` and `ml/artifacts/anomaly/iforest_v1.joblib` before/after the run -> both `OK` (byte-identical). `zscore_threshold=11.23` (tuned on validation users), `min_merchant_txns=5`, `cold_start_min_category_txns=20`.
- Cohort: **90 held-out test users** (30 per persona), 60-day baseline + 30-day eval window, anomaly prevalence 2.19%. Production runs **e. Frugal Union** (Isolation Forest disabled).

**Equal-budget comparison at 2% flag rate** (quantile thresholds per method):

| Method | PR-AUC (95% user-bootstrap CI) | Flag rate | P@2% | Event recall | FP / user / month |
| :--- | :---: | :---: | :---: | :---: | :---: |
| a. Robust Z-Score | 0.1773 (0.1242–0.2480) | 2.34% | 18.1% | 31.0% | 2.63 |
| b. Isolation Forest | 0.2636 (0.2110–0.3172) | 1.76% | 19.4% | 35.4% | 1.74 |
| c. Duplicate rule | 0.0925 (0.0624–0.1251) | 0.16% | 7.5% | 12.7% | 0.00 |
| d. Velocity burst | 0.3145 (0.2546–0.3621) | 4.27% | 28.2% | 33.5% | 4.52 |
| **e. Frugal Union (production)** | **0.5084 (0.4548–0.5632)** | 4.77% | 43.4% | 63.3% | 4.69 |
| f. Full Union | 0.5596 (0.5061–0.6115) | 2.17% | 44.3% | 75.9% | 1.24 |

Note: the budget is not actually equal for c, d and e (0.16%, 4.27%, 4.77%) because their scores have large ties (rule scores are 0/1), so a quantile threshold cannot hit exactly 2%. Compare these rows with care.

**At production (committed) thresholds** — event recall with Wilson 95% CI:

| Method | Flag rate | Event recall (Wilson 95% CI) | FP / user / month |
| :--- | :---: | :---: | :---: |
| a. Robust Z-Score | 0.37% | 24.7% (18.6–32.0%) | 0.09 |
| b. Isolation Forest | 0.42% | 18.4% (13.1–25.1%) | 0.24 |
| c. Duplicate rule | 0.16% | 12.7% (8.3–18.7%) | 0.00 |
| d. Velocity burst | 0.87% | 26.6% (20.3–34.0%) | 0.31 |
| **e. Frugal Union (production)** | **1.39%** | **63.3% (55.5–70.4%)** | **0.40** |
| f. Full Union | 1.70% | 74.1% (66.7–80.3%) | 0.64 |

**Event recall by type at production thresholds** (Wilson 95% CI):

| Type | Events | Z-Score | Duplicate | Velocity | **Frugal Union (prod)** | Full Union |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| amount_spike | 32 | 100.0% (89–100%) | 0.0% | 0.0% | **100.0% (89–100%)** | 100.0% (89–100%) |
| odd_hour | 41 | 0.0% (0–9%) | 0.0% | 0.0% | **0.0% (0–9%)** | 2.4% (0–13%) |
| new_merchant_large | 24 | 29.2% (15–49%) | 0.0% | 0.0% | **29.2% (15–49%)** | 95.8% (80–99%) |
| duplicate_charge | 20 | 0.0% | 100.0% (84–100%) | 5.0% (1–24%) | **100.0% (84–100%)** | 100.0% (84–100%) |
| burst_small | 41 | 0.0% | 0.0% | 100.0% (91–100%) | **100.0% (91–100%)** | 100.0% (91–100%) |

- **Change against the previous committed report (Phase 8, before the 8b gating)**:
  - `new_merchant_large` recall for Z-Score and Frugal Union dropped from 87.5% to **29.2%**. The cause is 8b's low-history gating: a first visit to a merchant has no merchant baseline, so no amount-spike alert is raised. This is the intended trade-off, but it is larger than 8b's replay suggested.
  - `amount_spike` recall rose from 75.0% to **100.0%**. This is because 8b added the per-merchant baseline.
- **No threshold change proposed.** The gaps are `odd_hour` (0%) and `new_merchant_large` in production (29.2%). Neither is a threshold problem: the first has no detector feature, and the second is a gating/design choice. A proposal would need validation-user evidence, which this run did not produce. See the deferred items.

### Item 5 — False alarms (**synthetic only**, measured 2026-12-09)
**(a) Why do bpcl / hpcl / indianoil get category-level baselines?** This was diagnosed on 12 simulated users (student/salaried/freelancer × seeds 101/202/303/404), 90 days from 2026-06-01, with simulator category hints. Each fuel transaction was scored with the production `merchant_or_category_median_and_mad`.
- There are 173 fuel transactions (10 / 15 / 20 per user: min / median / max). **147 were scored against the Transport category baseline and 26 against their own merchant baseline.**
- Prior same-brand fills at scoring time (count of transactions): 0: 36 · 1: 34 · 2: 33 · 3: 25 · 4: 19 · 5: 13 · 6: 8 · 7: 4 · 8: 1.
- 20 fuel transactions were flagged, **all at category scope**. Each had ≤ 4 prior fills at that brand, but 1–18 prior fills at *any* fuel brand.
- The median Transport baseline for the flagged transactions was ₹169 (ride fares), against a median flagged fill of ₹2,159.
- Merchant-scope fuel transactions flagged: **0 of 26**.
- **Cause**: the per-merchant path works, but a user's fills are spread across three brands. Each brand stays below `min_merchant_txns=5`, so scoring falls back to Transport, which is dominated by small ride fares.
- **Proposed fix (not applied; it needs validation-user evidence first)**: a merchant-group or sub-category baseline that pools hpcl / bpcl / indianoil as "fuel".

**(b) Changes**
- New config key `duplicate_min_amount_minor: 50000` (Rs 500) in [anomaly_thresholds.yaml](../ml/config/anomaly_thresholds.yaml).
  - The loader defaults it to 50000 when the key is absent. This adds a key; no existing threshold changed.
  - [DuplicateChargeDetector](../ml/models/anomaly/rules.py) ignores targets below this amount.
- New wording:
  - Duplicate: "Possible duplicate: ₹X at M charged twice within N min".
  - Burst (velocity and IF reasons): "Unusually many transactions: N in 60 minutes (scope)".
- Tests:
  - New file [test_duplicate_min_amount_and_wording.py](../ml/tests/test_duplicate_min_amount_and_wording.py), with 10 cases: boundary at 49,999 / 50,000, the configurable override, the missing-key default, and both wordings.
  - Existing duplicate fixtures were moved above the floor.
  - The API duplicate test now uses Rs 650 and asserts the new wording.
  - Results: `ml/tests` **117 passed**; `apps/api` (REDIS_URL unset) **50 passed**.

**(c) 12-user 90-day replay** (same users as (a); production Frugal Union + recurring suppression + daily cap; run twice in this session, with only the duplicate minimum changed)

| | duplicate min = 0 (old rule) | **duplicate min = Rs 500 (committed)** |
|---|---|---|
| Insights raised | 51 | **46** |
| Real (matches an injected anomaly) | 29 | **24** |
| False | 22 | **22** |
| False by type | amount_spike 21, burst_small 1 | amount_spike 21, burst_small 1 |
| Fuel (hpcl 8, bpcl 6, indianoil 5) share of false | 19 / 22 = 86.4% | **19 / 22 = 86.4%** |
| duplicate_charge alerts (amounts, Rs) | 7 real (50, 175, 198, 283, 432, 2,134, 3,708) | 2 real (2,134, 3,708) |
| Reasons not naming a specific signal | 0 | 0 |

- **What this shows, on synthetic data**:
  - The Rs 500 floor removed **5 alerts, and all 5 were real injected duplicates**. It removed **no false alarms**.
  - The simulator injects small duplicates and never generates legitimate repeat small purchases. So this data can show only the floor's cost, not its intended benefit (fewer alerts on two coffees).
  - The floor is kept at the requested Rs 500 as a product choice. Its benefit is unmeasured until there is real data.
- **The false alarms are fuel amount spikes** (see (a)). They are unchanged by (b).

**Held-out eval after the duplicate floor** (**synthetic only**). This is the same command as item 4, run at commit `bb39ccc`. The committed YAML and joblib were confirmed byte-identical with `sha256sum -c` (both `OK`). [ml/reports/anomaly_comparison.md](../ml/reports/anomaly_comparison.md) now reflects this run.

| At production thresholds | Before floor (item 4) | **After Rs 500 floor** |
| :--- | :---: | :---: |
| Duplicate rule, `duplicate_charge` event recall (20 events) | 100.0% (84–100%) | **45.0% (26–66%)** |
| Frugal Union (prod), `duplicate_charge` event recall | 100.0% (84–100%) | **50.0% (30–70%)** |
| Frugal Union (prod), overall event recall (Wilson 95% CI) | 63.3% (55.5–70.4%) | **57.0% (49.2–64.4%)** |
| Frugal Union (prod), FP / user / month | 0.40 | **0.40** |

- On held-out synthetic users, the floor **halves duplicate-charge recall with no false-positive reduction**.
- The requested default (Rs 500) is kept because it is a product decision. **Recommendation**: revisit it with real data, or lower it (for example to Rs 200). This is a proposal only; nothing was changed.

### Items 1, 2, 3, 6 and 7 — verified (measured 2026-12-09)
- **Item 1, alert cap by event day** (`759e720`):
  - New column `users.timezone` (default `Asia/Kolkata`; migration `0005_user_timezone`). The cap counts insights by the transaction's local event day.
  - [test_alert_cap_event_day.py](../apps/api/tests/test_alert_cap_event_day.py), 90-day backdated import: 7 insights over 4 event days, at most 2 per day; an explicit overflow day yields exactly 2; re-running analysis adds 0 (idempotent).
- **Item 2, pipeline ordering** (`bcf444e`):
  - `chain(categorize.si, analyze.si)` for new transactions; `TransactionCategorized` event in-process.
  - [test_pipeline_ordering.py](../apps/api/tests/test_pipeline_ordering.py), Celery dispatch path with categorisation delayed: the spike is analysed in "Food & Dining" and alerted as "15.6x your usual swiggy spend", not dropped as `Others`.
- **Item 3, evaluation safety** (`5ed7fc0`):
  - [ml/output_guard.py](../ml/output_guard.py) adds scratch-by-default and `--promote` (diff + confirmation).
  - The earlier crash was `UnicodeEncodeError` on `₹` (cp1252 console) at `evaluate.py:549`. It was raised *after* the YAML and joblib had already been overwritten. Fixed with UTF-8 stdout and scratch output.
  - [test_eval_output_safety.py](../ml/tests/test_eval_output_safety.py) covers this. Two full eval runs in this phase left the committed files byte-identical (sha256 `OK` both times).
- **Item 6, hermetic tests** (`a2c5d09`): `cache_backend` defaults to memory; Redis has short timeouts and a circuit breaker. With `REDIS_URL` unset, the API suite passed with 45 tests at that commit and **51** at the end of the phase.
- **Item 7, formatting and types**:
  - `fd6f376` (apps/api, 11 files) and `5e9f86b` (ml, 23 files) are formatting-only black commits.
  - After `5e9f86b`, ML tests still passed (117) and `black --check` is clean in both projects.
  - `c6ad438` fixes the 7 old strict-mypy errors in `ml/models/anomaly`:
    - `sklearn.*` and `joblib.*` were added to the existing `ignore_missing_imports` override (no new dependency);
    - `IsolationForestDetector.load` now type-checks the unpickled object.
  - Result: `mypy --strict models/anomaly models/recurring` -> **0 issues** (12 files).

### Item 8 — Git hygiene (no push performed)
- `.gitignore` covers the following, checked with `git check-ignore`:
  - `.env` and `apps/api/.env`;
  - `kaggle.json` and `ml/kaggle.json` (added in `d0d1ee3`);
  - `ml/data/raw/`;
  - `ml/artifacts/_scratch/`;
  - `ml/data/own_eval/my_transactions.csv` and `ml/reports/own_eval_errors.csv`.
- **Secrets scan.** No scanner is installed (gitleaks, trufflehog and detect-secrets are all absent, and none was installed). Instead, a regex scan ran over every blob of all 10 commits:
  - AWS / GitHub / Slack / OpenAI / Anthropic / Google keys, PEM private keys and JWTs -> **0 hits**.
  - Secret-like assignments -> only `.env.example` placeholders, test-only values (`test-secret-key-for-lumen-pytest-only-32chars`, `StrongPassword123!`) and variable names.
  - Sensitive filenames ever committed -> only `.env.example`.
  - 32-hex strings are MLflow model IDs.
- **Personal data, not secrets**:
  - Tracked `ml/mlflow.db` (1.1 MB) contains 99 absolute local paths that include the Windows username (`C:\Users\<name>`).
  - `mlruns/` (72 MB, 26 tracked files) holds model binaries.
  - Untracking either is the owner's decision (deferred).

### Additional fix found by the end-to-end run
- **Recurring-candidate upsert race** (`2d13ff2`):
  - In the first Docker run, 1 of 439 `analyze_transaction_insights` tasks failed with `UniqueViolation` on `uq_recurring_candidates_user_merchant`. Two concurrent tasks for one user both inserted the same merchant.
  - Fix: on `IntegrityError`, roll back and update the winner's row.
  - [test_recurring_upsert_race.py](../apps/api/tests/test_recurring_upsert_race.py) forces the race deterministically. It **fails without the fix** (IntegrityError) and passes with it, and it also checks that user B's row is untouched.

### End-to-end (Docker Compose; api/worker restarted on HEAD `2d13ff2`)
- `alembic current` -> `0005_user_timezone (head)`.
- Steps: register -> `POST /api/v1/demo/simulate` (salaried, seed 101, 90 days) -> 439 rows imported.
- Worker log since the run: **439 `categorize_transaction` succeeded, 439 `analyze_transaction_insights` succeeded, 0 raised, 0 UniqueViolation**.
- Each transaction has exactly 1 `ml_predictions` row, so each chain was dispatched once.
- `GET /api/v1/insights` -> 3 insights on 3 distinct event days (2026-09-13, 09-28, 10-14):
  - `amount_spike` bpcl "11.7x your usual Transport spend". This is a fuel false alarm; it now surfaces because categorisation precedes analysis.
  - `burst_small` swiggy and apollo pharmacy, "Unusually many transactions: 4 in 60 minutes (…)".
- `GET /api/v1/recurring/detected` -> 4 (cult.fit, amazon prime, netflix @ 0.855; landlord rent @ 0.7268).

### Deferred & Known Limitations
- **Fuel false alarms** (86.4% of replay false alarms; visible in the end-to-end run): a merchant-group / sub-category fuel baseline is proposed and needs validation-user evidence first.
- **Duplicate floor recall cost**: Rs 500 halves synthetic duplicate recall; revisit with real data.
- **`odd_hour`**: 0.0% (0–9%) recall in production; no detector feature covers it.
- **`new_merchant_large`**: 29.2% production recall after 8b's low-history gating; Isolation Forest would reach 95.8% but is disabled.
- **Equal-budget table caveat**: rule-based scores are tied, so the "2% budget" rows for the duplicate, velocity and Frugal methods flag 0.16% / 4.27% / 4.77% (and 0.07% / 4.27% / 4.71% after the floor).
- **mypy outside anomaly/recurring**: `mypy --strict ml/` still reports 24 older errors in 11 files (categorizer embedding/tfidf/train/retrain/prepare_data/eval_own/finalize/run_ab_comparison, forecaster sarima, 2 tests). Mostly `no-any-return` and missing stubs. Not in the Phase 8c scope.
- **ruff debt in ML**: `ruff check ml/` reports 196 errors before the ML black commit and **82** after it. Most are E501 in the historical categorizer and recurring evaluate scripts, plus 13 I001 and 2 B905. Not fixed in 8c.
- **Tracked `ml/mlflow.db` / `mlruns/`**: these contain local paths and model binaries. Untracking is the owner's decision.
- **Carried over**: MoneyData validation, the Phase 6 acceptance run, and own-data categoriser evaluation.
