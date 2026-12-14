# Lumen Phase Status

Verification notes from Phase 8 on. Phases 1 to 7 are covered by their ADRs. Phase 9b has no section here; see [ADR-0013](adr/ADR-0013-phase-9b-direction-imports-auth-personas.md).

**How to read the figures.** Each phase records what was measured on its own date. On 2026-12-13 every figure in this file was checked against the current reports and code:

- *re-measured*: run again on 2026-12-13 with the same result, or with the new result given;
- *(not re-measured)*: only true of the code and date of that phase;
- test counts are those of their phase. The current counts are in [Phase 9h](#phase-9h--model-health).

Commits are named by their subject line. All model figures come from simulated users unless a line says otherwise.

## Phase 8 — Anomaly Detection, Recurring Payment Detection & Insights Integration
- **Status**: Verified (Synthetic + Integration + Smoke Gate)
- **Date**: 2026-12-06

### What Was Built
- **Simulator** ([simulator.py](../ml/data/simulator.py)): Extended with 5 labelled anomaly types (`amount_spike`, `odd_hour`, `new_merchant_large`, `duplicate_charge`, `burst_small`) and persona-realistic normal hour weights.
- **Anomaly Detection** ([ml/models/anomaly/](../ml/models/anomaly/__init__.py), [anomaly_thresholds.yaml](../ml/config/anomaly_thresholds.yaml)): `RobustZScoreDetector` (per-merchant `>= 5` / per-category / `< 20` cold-start global prior), `IsolationForestDetector`, `DuplicateChargeDetector`, `VelocityBurstDetector`, and `CombinedAnomalyDetector` (union ranked by calibrated severity; `Frugal Union` selected for production).
- **Recurring Detection** ([ml/models/recurring/](../ml/models/recurring/__init__.py), [recurring_thresholds.yaml](../ml/config/recurring_thresholds.yaml)): Algorithmic detector for `weekly`/`monthly`/`quarterly`/`yearly` (`2` occurrences for yearly, `3` for others), variable bills, missed months, price changes, and anomaly suppression (`should_suppress_amount_anomaly`).
- **API & Persistence** ([0004_insights_and_recurring.py](../apps/api/alembic/versions/0004_insights_and_recurring.py), [insight_service.py](../apps/api/src/lumen_api/services/insight_service.py), [insights.py](../apps/api/src/lumen_api/api/routes/insights.py)): `insights`, `insight_feedback`, `user_anomaly_preferences`, and `recurring_candidates` tables; `TransactionCreated` Celery + inline pipeline with dedupe, daily alert cap, feedback down-weighting, and `GET /api/v1/insights`, `POST /api/v1/insights/{id}/feedback`, `GET /api/v1/recurring/detected`, `POST /api/v1/recurring/{id}/confirm|reject`.

### What Was Verified (Commands & Results)
- `ml/.venv/Scripts/python.exe -m pytest ml/tests -q` -> **78 passed** at the time (including `test_anomaly_detectors.py` and `test_recurring_detector.py`).
- `ml/.venv/Scripts/python.exe -m ml.models.anomaly.evaluate` -> **Synthetic-only** 90 held-out test users: `Frugal Union` `PR-AUC=0.3562 (0.2926–0.4245)`, `Event Recall=67.7%`, `FP/user/month=1.93` (2% budget) / `1.62` (native); superseded by Phase 8c. Credit-card benchmark (`creditcard.csv`): `IsolationForest PR-AUC=0.0282`, `LogisticRegression PR-AUC=0.7683` (re-measured, unchanged).
- `ml/.venv/Scripts/python.exe -m ml.models.recurring.evaluate` -> **Synthetic-only** 30 users: `Precision=98.4%`, `Recall=100.0%`, `Next-Date MAE=0.00 days`. Re-measured with the later merchant filter: precision 100.0%, the rest unchanged.
- `apps/api`: `mypy src` (`0` errors), `ruff check`, `pytest` (all passing including `test_insights_and_recurring.py`).
- Docker Compose 60-day smoke gate (`postgres`, `redis`, `api`, `worker`): verified end-to-end 60-day simulation producing `insights` and `recurring_candidates` *(not re-measured)*.

### Deferred & Known Limitations
- **Real-data validation deferred**: `ml/data/raw/moneydata/` is not present; recurring detection has been validated on synthetic subscriptions only.
- **Synthetic anomaly labels only**: Simulator-injected anomalies (`2.19%` prevalence) are synthetic; `odd_hour` (`0–2.4%` recall; re-measured: 0% in production, 2.4% with the Isolation Forest) is not reliably detected and is excluded from user-facing claims.

---

## Phase 8b — Alert Gating, Recurring Merchant Filter & Graded Confidence
- **Status**: Verified (unit + synthetic replay + Docker Compose end-to-end); deferred items listed below
- **Date**: 2026-12-09
- **Decision record**: [ADR-0009](adr/ADR-0009-alert-gating-and-graded-recurring-confidence.md)

### What Changed
- **Amount-spike gating** ([zscore.py](../ml/models/anomaly/zscore.py), [combined.py](../ml/models/anomaly/combined.py), [isolation_forest.py](../ml/models/anomaly/isolation_forest.py)): no amount-spike alert for the `Others` category or for baselines below the configured minimum history (`min_merchant_txns=5` merchant / `cold_start_min_category_txns=20` category); such scores are skipped (unflagged, no ratio reason) with `low_confidence=True`. An unreliable z-score no longer inflates union severity, and a duplicate/velocity flag is no longer marked `low_confidence` because amount history is short.
- **Recurring merchant filter** ([detector.py](../ml/models/recurring/detector.py)): narrations whose every token is generic/non-merchant (`bill`, `payment`, `transfer`, `upi`, `neft`, `autopay`, …) or numeric are rejected; specific merchants containing such words (e.g. `bescom bill payment`) are kept.
- **Graded recurring confidence**: `0.30·regularity + 0.20·interval stability (std of gap residuals) + 0.25·amount stability (CV) + 0.25·occurrences (gaps/(gaps+2))`; strictly < 1.0.

### What Was Verified (Commands & Results, measured 2026-12-09; not re-measured unless marked)
- `ml/.venv/Scripts/python.exe -m pytest ml/tests -q` -> **101 passed** (new: low-history boundary at `min_merchant_txns`, `Others` never flagged, combined severity/low-confidence, IF reason gating, generic narrations rejected, confidence monotone in occurrences / interval variance / amount stability and < 1.0).
- `ruff check` + `black --check` clean on all touched ML files; `mypy --strict` on `ml/models/anomaly` + `ml/models/recurring`: no new errors (7 pre-existing: missing sklearn/joblib stubs + one `joblib.load` `Any` return).
- `apps/api`: `mypy src` -> 0 errors in 70 files; `ruff check .` -> clean; `REDIS_URL=redis://localhost:6379/15 pytest` -> **40 passed** (incl. `test_insights_and_recurring.py`, isolation tests).
- `ml.models.recurring.evaluate` (**synthetic only**, 30 users): Precision **100.0%** (was 98.4%), Recall **100.0%**, Next-date MAE **0.00 days** (re-measured, unchanged).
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
- **Phase 6 acceptance run**: still outstanding. Nothing in the repository defines what it has to show.
- **Own-data categoriser evaluation**: categoriser not yet evaluated on the user's own labelled transactions.
- **Anomaly evaluation not re-measured for 8b** (closed in 8c: the script writes to scratch, and the evaluation was re-measured): `python -m ml.models.anomaly.evaluate` re-tuned `zscore_threshold` from a fixed alert budget and **overwrote** `ml/config/anomaly_thresholds.yaml` (dropping `min_merchant_txns`) and `ml/artifacts/anomaly/iforest_v1.joblib`. Run during 8b it re-tuned 11.23 → 4.72 (budget re-spent once low-confidence scores became zero) and then crashed printing `₹` on a cp1252 console; both files were restored to `HEAD`. Phase 8 Frugal Union metrics therefore predate 8b. Fix the script (write tuned thresholds to a candidate file, UTF-8 output, preserve keys) before re-measuring and deciding on a re-tune.
- **Daily alert cap keyed on wall-clock day** (closed in 8c: the cap counts by the transaction's local day): a 90-day backfill produces at most `daily_alert_cap_per_user` (2) insights, as seen in the end-to-end run.
- **Categorise vs analyse ordering (unverified risk)** (closed in 8c: the tasks are chained): Celery runs `categorize_transaction` and `analyze_transaction_insights` concurrently; a transaction analysed before categorisation is treated as `Others` and, after 8b, never yields an amount-spike alert. Verify ordering or chain the tasks.
- **Pre-existing lint drift** (closed in 8c: the files were formatted, and the tests need no Redis): 11 `apps/api` files fail `black --check` (ingestion/repository modules from earlier phases; not touched in 8b). Host-run API tests need `REDIS_URL` pointing at a reachable Redis (the default `redis://redis:6379` only resolves inside Compose).

## Phase 8c — Cleanup Before Frontend (alert cap, pipeline order, eval safety, re-measure, false alarms, hermetic tests, formatting, git)
- **Status**: Verified (unit + integration + synthetic eval/replay + Docker Compose end-to-end); deferred items listed below
- **Date**: 2026-12-09
- **Decision record**: [ADR-0010](adr/ADR-0010-pipeline-ordering-event-day-cap-and-eval-safety.md)

### Phase gates (measured 2026-12-09, at the final code commit; not re-measured)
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

> These tables are from before the Rs 500 duplicate floor (item 5), which changed the duplicate and union rows. The current figures are in [ml/reports/anomaly_comparison.md](../ml/reports/anomaly_comparison.md); a run on 2026-12-13 reproduced that report exactly.

- Command: `ml/.venv/Scripts/python.exe -m ml.models.anomaly.evaluate` (no `--retune`, no `--promote`) at "fix(ml): evaluation/training scripts write to _scratch" ([ADR-0010](adr/ADR-0010-pipeline-ordering-event-day-cap-and-eval-safety.md)); 12 min 32 s; exit 0. Outputs went to `ml/artifacts/_scratch/anomaly_eval/`; the report was then copied to [ml/reports/anomaly_comparison.md](../ml/reports/anomaly_comparison.md).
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

### Item 5 — False alarms (**synthetic only**, measured 2026-12-09; (a) and (c) not re-measured)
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

**Held-out eval after the duplicate floor** (**synthetic only**). This is the same command as item 4, run at "feat(ml): configurable duplicate-charge minimum (Rs 500) and softer duplicate/burst wording". Re-measured on 2026-12-13: the "after" column is unchanged. The committed YAML and joblib were confirmed byte-identical with `sha256sum -c` (both `OK`). [ml/reports/anomaly_comparison.md](../ml/reports/anomaly_comparison.md) now reflects this run.

| At production thresholds | Before floor (item 4) | **After Rs 500 floor** |
| :--- | :---: | :---: |
| Duplicate rule, `duplicate_charge` event recall (20 events) | 100.0% (84–100%) | **45.0% (26–66%)** |
| Frugal Union (prod), `duplicate_charge` event recall | 100.0% (84–100%) | **50.0% (30–70%)** |
| Frugal Union (prod), overall event recall (Wilson 95% CI) | 63.3% (55.5–70.4%) | **57.0% (49.2–64.4%)** |
| Frugal Union (prod), FP / user / month | 0.40 | **0.40** |

- On held-out synthetic users, the floor **halves duplicate-charge recall with no false-positive reduction**.
- The requested default (Rs 500) is kept because it is a product decision. **Recommendation**: revisit it with real data, or lower it (for example to Rs 200). This is a proposal only; nothing was changed.

### Items 1, 2, 3, 6 and 7 — verified (measured 2026-12-09)
- **Item 1, alert cap by event day** ("fix(api): count daily alert cap by transaction event day in user timezone", [ADR-0010](adr/ADR-0010-pipeline-ordering-event-day-cap-and-eval-safety.md)):
  - New column `users.timezone` (default `Asia/Kolkata`; migration `0005_user_timezone`). The cap counts insights by the transaction's local event day.
  - [test_alert_cap_event_day.py](../apps/api/tests/test_alert_cap_event_day.py), 90-day backdated import: 7 insights over 4 event days, at most 2 per day; an explicit overflow day yields exactly 2; re-running analysis adds 0 (idempotent).
- **Item 2, pipeline ordering** ("fix(api): run insight analysis only after categorisation completes", [ADR-0010](adr/ADR-0010-pipeline-ordering-event-day-cap-and-eval-safety.md)):
  - `chain(categorize.si, analyze.si)` for new transactions; `TransactionCategorized` event in-process.
  - [test_pipeline_ordering.py](../apps/api/tests/test_pipeline_ordering.py), Celery dispatch path with categorisation delayed: the spike is analysed in "Food & Dining" and alerted as "15.6x your usual swiggy spend", not dropped as `Others`.
- **Item 3, evaluation safety** ("fix(ml): evaluation/training scripts write to _scratch; --promote to update committed files", [ADR-0010](adr/ADR-0010-pipeline-ordering-event-day-cap-and-eval-safety.md)):
  - [ml/output_guard.py](../ml/output_guard.py) adds scratch-by-default and `--promote` (diff + confirmation).
  - The earlier crash was `UnicodeEncodeError` on `₹` (cp1252 console) at `evaluate.py:549`. It was raised *after* the YAML and joblib had already been overwritten. Fixed with UTF-8 stdout and scratch output.
  - [test_eval_output_safety.py](../ml/tests/test_eval_output_safety.py) covers this. Two full eval runs in this phase left the committed files byte-identical (sha256 `OK` both times).
- **Item 6, hermetic tests** ("fix(api): hermetic tests - in-memory cache by default, fast Redis fallback"): `cache_backend` defaults to memory; Redis has short timeouts and a circuit breaker. With `REDIS_URL` unset, the API suite passed with 45 tests at that commit and **51** at the end of the phase.
- **Item 7, formatting and types**:
  - Two commits only apply black: "style(api): black formatting only (11 files, no behaviour change)" and "style(ml): black formatting only (23 files, no behaviour change)".
  - After them, ML tests still passed (117) and `black --check` is clean in both projects.
  - "fix(ml): resolve the 7 strict-mypy errors in ml/models/anomaly" fixes the 7 old strict-mypy errors in `ml/models/anomaly`:
    - `sklearn.*` and `joblib.*` were added to the existing `ignore_missing_imports` override (no new dependency);
    - `IsolationForestDetector.load` now type-checks the unpickled object.
  - Result: `mypy --strict models/anomaly models/recurring` -> **0 issues** (12 files).

### Item 8 — Git hygiene (no push performed)
- `.gitignore` covers the following, checked with `git check-ignore`:
  - `.env` and `apps/api/.env`;
  - `kaggle.json` and `ml/kaggle.json` (added in "chore(git): ignore kaggle.json credentials");
  - `ml/data/raw/`;
  - `ml/artifacts/_scratch/`;
  - `ml/data/own_eval/my_transactions.csv` and `ml/reports/own_eval_errors.csv`.
- **Secrets scan.** No scanner was installed at the time (since Phase 9g, gitleaks scans the whole history in CI). Instead, a regex scan ran over every blob of the 10 commits that existed then:
  - AWS / GitHub / Slack / OpenAI / Anthropic / Google keys, PEM private keys and JWTs -> **0 hits**.
  - Secret-like assignments -> only `.env.example` placeholders, test-only values (`test-secret-key-for-lumen-pytest-only-32chars`, `StrongPassword123!`) and variable names.
  - Sensitive filenames ever committed -> only `.env.example`.
  - 32-hex strings are MLflow model IDs.
- **Personal data, not secrets**:
  - Tracked `ml/mlflow.db` (1.1 MB) contains 99 absolute local paths that include the Windows username.
  - `mlruns/` (72 MB, 26 tracked files) holds model binaries.
  - Closed later: neither is tracked any more, and neither is in the published history.

### Additional fix found by the end-to-end run
- **Recurring-candidate upsert race** ("fix(api): recurring-candidate upsert survives concurrent insert by another analysis task"):
  - In the first Docker run, 1 of 439 `analyze_transaction_insights` tasks failed with `UniqueViolation` on `uq_recurring_candidates_user_merchant`. Two concurrent tasks for one user both inserted the same merchant.
  - Fix: on `IntegrityError`, roll back and update the winner's row.
  - [test_recurring_upsert_race.py](../apps/api/tests/test_recurring_upsert_race.py) forces the race deterministically. It **fails without the fix** (IntegrityError) and passes with it, and it also checks that user B's row is untouched.

### End-to-end (Docker Compose, on the commit of that fix; not re-measured)
- `alembic current` -> `0005_user_timezone (head)`.
- Steps: register -> `POST /api/v1/demo/simulate` (salaried, seed 101, 90 days) -> 439 rows imported.
- Worker log since the run: **439 `categorize_transaction` succeeded, 439 `analyze_transaction_insights` succeeded, 0 raised, 0 UniqueViolation**.
- Each transaction has exactly 1 `ml_predictions` row, so each chain was dispatched once.
- `GET /api/v1/insights` -> 3 insights on 3 distinct event days (2026-09-13, 09-28, 10-14):
  - `amount_spike` bpcl "11.7x your usual Transport spend". This is a fuel false alarm; it now surfaces because categorisation precedes analysis.
  - `burst_small` swiggy and apollo pharmacy, "Unusually many transactions: 4 in 60 minutes (…)".
- `GET /api/v1/recurring/detected` -> 4 (cult.fit, amazon prime, netflix @ 0.855; landlord rent @ 0.7268).

### Deferred & Known Limitations
- **Fuel false alarms** (86.4% of replay false alarms *(not re-measured)*; visible in the end-to-end run): a merchant-group / sub-category fuel baseline is proposed and needs validation-user evidence first.
- **Duplicate floor recall cost**: Rs 500 halves synthetic duplicate recall; revisit with real data.
- **`odd_hour`**: 0.0% (0–9%) recall in production; no detector feature covers it.
- **`new_merchant_large`**: 29.2% production recall after 8b's low-history gating; Isolation Forest would reach 95.8% but is disabled.
- **Equal-budget table caveat**: rule-based scores are tied, so the "2% budget" rows for the duplicate, velocity and Frugal methods flag 0.16% / 4.27% / 4.77% (and 0.07% / 4.27% / 4.71% after the floor).
- **mypy outside anomaly/recurring** *(not re-measured)*: `mypy --strict ml/` still reports 24 older errors in 11 files (categorizer embedding/tfidf/train/retrain/prepare_data/eval_own/finalize/run_ab_comparison, forecaster sarima, 2 tests). Mostly `no-any-return` and missing stubs. Not in the Phase 8c scope.
- **ruff debt in ML**: `ruff check ml/` reports 196 errors before the ML black commit and **82** after it (re-measured: **84**, and CI still does not lint `ml/`). Most are E501 in the historical categorizer and recurring evaluate scripts, plus 13 I001 and 2 B905. Not fixed in 8c.
- **Tracked `ml/mlflow.db` / `mlruns/`**: closed later, see item 8.
- **Carried over**: MoneyData validation, the Phase 6 acceptance run, and own-data categoriser evaluation.

## Phase 9 — Frontend on the real API (Stages 0–4)

ADRs: [ADR-0011](adr/ADR-0011-frontend-data-contract-additions.md) (API additions), [ADR-0012](adr/ADR-0012-frontend-architecture.md) (frontend architecture). Endpoint map and API gaps: [frontend-api-map.md](frontend-api-map.md). Bundle and Lighthouse: [frontend-performance.md](frontend-performance.md).

### What was built
- **Stage 0 (API):** a prediction on every transaction, `/analytics/daily` (local-day buckets, top merchant) and `/analytics/flows`, all with isolation tests.
- **Stages 1–3 (web):**
  - typed client (generated from OpenAPI) with in-memory auth and single-flight refresh;
  - query hooks; shell, routing and motion layer;
  - widget library with typed fixtures used only on `/dev`.
- **Stage 4A–E:** every page wired to the API:
  - Review Stack with optimistic answers, rollback and undo (Y/N/E/←/→/Z);
  - insights and recurring;
  - forecast ribbon and budget tides as ranges, with a "Limited data" badge.
- **Stage 4F:** lazy routes, a bundle-size gate in the build, and accessibility fixes.
- **Stage 4G:** MSW tests, one Playwright end-to-end test, `npm test` in CI.
- **Stage 4H:** a smoke gate on the real stack (`apps/web/scripts/smoke.mjs`).

### Phase gates

**Web, measured 2026-12-10 at the end of Stage 4H** (not re-measured; today's gates are in Phase 9g):

| Gate | Result |
|---|---|
| `npm run lint` | clean |
| `npm run format:check` | clean |
| `npm run typecheck` | clean (app and e2e) |
| `npm test` | 8 files, **180 passed, 2 skipped** (the skips are the "empty" case for `/auth/me` and `/transactions/{id}`, which have no empty shape) |
| `npm run build` | passes, including both gates (below) |

Build gates:
- **No fixtures in the bundle:** passes.
- **Size gate** (re-measured on 2026-12-13: entry 199.48 KiB, 64.25 KiB gzip; initial JS 177.95 KiB gzip; largest lazy chunk 353.80 KiB; CSS 56.65 KiB; all within budget). Original run:

  | Measure | Size | Budget |
  |---|---|---|
  | Entry | 192.98 KiB (62.26 KiB gzip) | 350 KiB |
  | Initial JS | 175.93 KiB gzip | 210 KiB |
  | Largest lazy chunk (AnalyticsPage) | 446.83 KiB | 500 KiB |
  | CSS | 53.98 KiB | 80 KiB |

**API:**
- Measured 2026-12-10: `ruff check src tests` passes; `black --check` reports 96 files unchanged; `mypy src` finds no issues in 71 files; `mypy --strict` on domain and services finds no issues in 25 files.
- `pytest`: **67 passed**, measured at "fix(api): idempotent insight feedback; budget writes refresh budget risk" ([ADR-0011](adr/ADR-0011-frontend-data-contract-additions.md)).

**End to end (Playwright, real compose stack plus Vite dev server, no mocks):** `e2e/review-stack.spec.ts` passed on 2 consecutive runs (1.3 min each). Re-measured on 2026-12-13: passed in 11.1 s. Steps:
1. register, log in;
2. first wallet;
3. simulate 30 days;
4. Review Stack: N, choose a different category with the arrow keys, Tab, Enter;
5. the toast shows the new category, and `GET /transactions/{id}` has it with `needs_review: false`;
6. Z: `POST /ml/feedback/{id}/undo` returns 200, the card returns, and the API shows `needs_review: true`.

**Lighthouse (from Stage 4F, medians of 3 runs; not re-measured):**

| Page | Mobile | Desktop |
|---|---|---|
| Dashboard, light | 48 | 90 |
| Dashboard, dark | 51 | 91 |
| `/login` | 86 | 99 |

Accessibility is **100** on every audited page. Mobile uses simulated slow 4G with a 4× slower CPU.

### Smoke gate (real stack, fresh user, no mocks), measured 2026-12-10

> Re-measured on 2026-12-13 with the current code: 335 transactions imported and categorised 20 s after the run began (211 s before), 32 screenshots, 0 problems and no failed API call. The figures below are the original run.

`node apps/web/scripts/smoke.mjs`:
- **Setup through the UI:** register; first wallet (opening balance ₹50,000); Settings → Simulate 90 days; three budgets; a goal with a ₹35,000 contribution.
- **Import:** 437 transactions; the toast appeared **211 s** after the run began. The worker had categorised 437/437 by the first check (1 s later).
- **Screenshots:** 8 pages (dashboard, transactions, wallets, budgets, goals, recurring, analytics, insights) × light/dark × 1440/390, full page. That is **32 files, 6.9 MB**, in [docs/screenshots/phase9/](screenshots/phase9/). They are captured with reduced motion so no chart is caught mid-reveal.
- **Problems recorded:** 1, the expected `401` from the boot-time `POST /auth/refresh` on `/register` (no cookie yet). No page errors, no failed requests, and no "couldn't reach Lumen" screens.
- **Every endpoint the UI called** ([smoke-report.json](screenshots/phase9/smoke-report.json)), all 2xx except that one 401:

| Endpoint | Calls | Status |
|---|---:|---|
| `POST /auth/register` | 1 | 201 |
| `POST /auth/refresh` | 36 | 200 ×35, 401 ×1 |
| `GET /auth/me` | 1 | 200 |
| `POST /wallets` · `GET /wallets` | 1 · 38 | 201 · 200 |
| `POST /demo/simulate` | 1 | 201 |
| `GET /transactions` | 9 | 200 |
| `GET /categories` | 14 | 200 |
| `GET /notifications` | 43 | 200 |
| `POST /budgets` · `GET /budgets` | 3 · 13 | 201 · 200 |
| `POST /goals` · `GET /goals` · `POST /goals/{id}/contributions` | 1 · 7 · 1 | 201 · 200 · 201 |
| `GET /analytics/summary` · `/daily` · `/monthly-trend` · `/category-breakdown` · `/flows` | 10 · 9 · 9 · 4 · 4 | 200 |
| `GET /ml/forecast` · `/ml/budget-risk` · `/ml/review-queue` | 5 · 13 · 5 | 200 |
| `GET /insights` · `GET /recurring/detected` | 9 · 4 | 200 |

The end-to-end test and the Stage 4C/4D live checks also exercised these, all 2xx: `POST /auth/login`, `GET /transactions/{id}`, `POST /ml/feedback` (201), `POST /ml/feedback/{id}/undo` (200), `POST /insights/{id}/feedback`, `POST /recurring/{id}/confirm|reject`.

### Fixed during Phase 9 (each with a test that fails without the fix)
- `POST /insights/{id}/feedback` is idempotent (row lock, one commit, `created: false` on a repeat) ([ADR-0011](adr/ADR-0011-frontend-data-contract-additions.md)).
- Budget create, update and delete clear that user's cached `/ml/budget-risk` through a `BudgetChanged` event (same commit).
- Web: the modal had lost its `dialog` role; four accessibility issues found by Lighthouse; a stale `lumen-web` container shadowed port 5173 and invalidated early Lighthouse runs (removed, then re-measured).

### Deferred & known limitations
- **Bulk import holds the request open** (closed in 9b: imports run in the background, [ADR-0013](adr/ADR-0013-phase-9b-direction-imports-auth-personas.md)).
  - `IngestionService.ingest` publishes `TransactionCreated` for each row inside the request, and its handlers run inline: budget evaluation, the Celery dispatch, and forecast cache invalidation.
  - Measured at about 0.5 s a row: about 4 min for 437 rows (worker log: 437 dispatches between 06:24 and 06:28 UTC). This applies to CSV import too.
  - Proposed fix: dispatch in batch after commit, then invalidate once per user.
- **The categoriser labels income with expense categories** (closed in 9b: labels follow the direction; re-measured: 0 of 150 simulated credits get an expense label, 27 before). In the smoke run the three salary credits came out as Bills & Utilities, Transfers and uncategorised (needs review). The Money River and the income figures show the API's data as is. An income label set, or skipping income, needs an ML change and a re-evaluation.
- **The simulator persona spends more than it earns** (closed in 9f: `balanced` is the default). Net worth is −₹1,66,773 after 90 days with a ₹50,000 opening balance. This is the real ledger, not a UI error.
- **Auth rate limit and repeated reloads** (closed in 9g: refresh has its own limit, per session). Each full page load restores the session through `/auth/refresh`, which shares the 10 requests per 60 s auth limit. A client that reloads more than about 10 times a minute gets 429s. The app keeps the session and shows a retry screen rather than signing out. The smoke script paces its page loads (6.5 s apart) for this reason. Exempting refresh from the limit, or giving it its own limit, is an API decision.
- **API gaps (listed, not faked):** no `timezone` on `/auth/me`; no net-worth history; no `needs_review` filter on `/transactions`; no undo for insight or recurring answers; `monthly-trend` bucketed by UTC month.
- **Mobile performance:** the dashboard scores about 50 on mobile Lighthouse. LCP is about 92% render delay under the 4× slower CPU.
- **At 390 px the Money River scrolls sideways** inside its panel, by design. The "Largest flows" list below it carries the same figures.
- **Not in CI:** the Playwright test needs the compose stack, so it runs locally (`npm run e2e`).
- **Carried over:** HealthScore was dropped from Phase 9 (the API has no source for it).

**Status:** Stages 0–4 verified. Not tagged.

## Phase 9c — Single-tenant demo, held-out replay, MLflow lifecycle

Not tagged. ADR: [ADR-0014](adr/ADR-0014-single-tenant-demo-replay-and-model-lifecycle.md) (amends ADR-0006's consensus rule). Workflow and measured run: [DEMO_WORKFLOW.md](DEMO_WORKFLOW.md). The multi-user schema, `user_id` scoping and the existing isolation tests are unchanged.

### What was built
1. **Demo mode.**
   - `REGISTRATION_ENABLED`: closed by default in production; a closed register call returns 403 `AUTH_REGISTRATION_CLOSED`, and the UI hides sign-up.
   - `cli seed-demo|reset-demo` seeds 4 wallets (bank, UPI, cash, credit card), 12 budgets across 2 months and 2 goals.
   - "Enter demo" signs in on the server. Password change and account deletion are refused for the demo account (both endpoints are new).
   - Admin-only `POST /admin/demo/reset` (`X-Admin-Token`).
2. **Held-out replay.**
   - `ml/data/replay.py` builds the pool from `final_test` and `merchant_heldout`, filtered against every train/val file: 9,723 rows, 8,143 merchants, with a hashed manifest (re-counted, unchanged). 1,618 of the rows are simulator output, and because merchants repeat, they supply about 80% of what a replay shows (81.3% over 20 runs).
   - `ReplaySource` adds no label. True labels go to `replay_labels` (migration 0008).
   - Instant N-day replay, a paced live stream (pull-based ticks with a compare-and-set cursor), `GET /demo/replay/accuracy`, and a Settings panel labelled "simulated/replayed".
3. **MLflow lifecycle.**
   - `ml/tracking.py`, driven by `OutputGuard`: params, metrics, data hashes, git commit and artifacts for every training and evaluation script.
   - Registry `lumen-categorizer` with `candidate` / `production` aliases, a gate-controlled promotion, and rollback.
   - A manifest is exported whenever the alias moves.
   - New `trainer` (Celery `training` queue) and `mlflow` (UI on :5000) services.
   - The API loads the model by manifest with a hash check, reloads it on change, and reports it at `/health` and `GET /ml/model-health`.
4. **K-count retrain rule.** A merchant qualifies after `RETRAIN_MIN_CORRECTIONS` (default 3) corrections to the same label, replacing "3 distinct users". The rule lives in `ml/models/categorizer/feedback_rule.py`, shared by the API and the trainer.

### Phase gates (measured 2026-12-12; live timings not re-measured)
- `apps/api`: `pytest` 96 passed; `ruff`, `black --check` clean; `mypy` (strict) 0 issues in 82 files.
- `ml`: `pytest ml/tests` 161 passed. New tests:
  - registry lifecycle (bootstrap, promotion, rejection, rollback, hash mismatch);
  - tracking (params, metrics, hashes, commit, artifacts; every training/eval script logs);
  - K-count rule;
  - replay leakage (0 of 9,723 pool rows overlap training; an injected training row is caught).
- `apps/web`: `vitest` 188 passed, 2 skipped; `tsc --noEmit` and `eslint` clean.
- Live stack:
  - demo flow: register 403 in 10.8 ms; Enter demo 200 in 75.2 ms; reset 200 in 403.4 ms;
  - 60-day replay: 312 rows, batch processed in 6.56 s;
  - live stream: 2 rows every 4 s at 30 rows/min;
  - end-to-end retrain: 79.1 s, gate **rejected**. Figures are in DEMO_WORKFLOW.md.

### Deferred & known limitations
- **Gate cannot see new merchants** (resolved in Phase 9e). The validation set has none of the demo's merchants, so corrections on them never show a validation gain and are rejected (Δ 0.0, noise 0.0 in the measured run). They still help the user through per-user overrides.
- **Low accuracy on held-out merchants.** Online accuracy with v3.0: auto-apply 77.9%, review 69.7%, suggest-only 0.0% *(not re-measured)*. That is far below validation-set figures. Offline, on 50 simulated merchants it has never seen, v3 scores macro-F1 0.5990 (95% CI 0.4353–0.6555) and 85.0% of its auto-applied labels are right (re-measured, unchanged).
- **Live stream needs a poller.** It advances only when ticked (the Settings panel polls every 5 s while open). No scheduler was added.
- **Local state only.** The MLflow store, manifest, retrain history, replay pool and model binaries are not committed; rebuild them with `ml.data.replay build` and `ml.registry.lifecycle bootstrap`.
- **Pre-existing `ml/` lint findings.** Ruff findings in `ml/` (import order, long lines) were left as they were. CI does not lint `ml/`; the new and changed ML files are clean.
- **Purged dev account.** On the development database, the first `seed-demo` found an existing `demo@example.com` account (a leftover dev/smoke user) and purged its rows (658 transactions with their predictions and feedback) before seeding. Phase 9e makes this impossible without a flag, a confirmation and a backup.

## Phase 9d — Forecaster off the request path

Not tagged. ADR with all measurements: [ADR-0015](adr/ADR-0015-precomputed-forecasts.md) (amends ADR-0007 §5).

### What was built
- **Precompute.** The Celery task `lumen.ml.precompute_forecast` fits and stores each user's 90-day forecast, total and per category, in `forecast_snapshots` (migration 0009). It runs after imports, categorisation and transaction create, update and delete, debounced per user (`FORECAST_REFRESH_DEBOUNCE_SECONDS`, default 10). Without Celery, writes compute inline (tests).
- **Read-only endpoints.** `GET /ml/forecast` and `/ml/budget-risk` read the stored run and return `status` (`ready`, `stale`, `computing`), `model_version`, `input_hash` and `computed_at`; the forecast also returns `data_sufficiency`. With nothing stored they return the moving-average baseline at once and request a compute. Budget risk runs its Monte Carlo over the stored quantiles.
- **Dashboard.** The forecast shows "Computing", "Updating" or "Limited data" and polls until ready. Budget estimates say when they are provisional.
- **Fixes found on the way** (details in the ADR): the worker's Redis cache failed after its first task; the redis-py pin stopped a freshly built worker from starting; a Celery send blocked for over a minute with Redis down.

### Phase gates (measured 2026-12-12; live timings not re-measured)
- `apps/api`: `pytest` 106 passed; `ruff` and `black --check` clean; `mypy` 0 issues in 87 files. Migration 0009 upgrades, downgrades and shows no drift on Postgres.
- `ml`: `pytest ml/tests` 161 passed.
- `apps/web`: `vitest` 193 passed, 2 skipped; `tsc --noEmit` and `eslint` clean.
- New tests:
  - no model is fitted during a request;
  - the read path cannot import a fitting forecaster;
  - snapshots and cache keys are isolated per user and per model version;
  - the debounce, and a broker that fails or hangs;
  - a stored horizon slice equals a direct forecast.
- Live stack, p50: a forecast read that used to fit went from 1088 ms to 34 ms (443 rows) and from 1943 ms to 48 ms (1,683 rows). Task duration is 2.27 s and 3.27 s.

### Deferred & known limitations
- **Cache hits are slower than before** (about 8 ms to 25–46 ms), because each read hashes the expense history. Reduced in Phase 9e: only the first read after a write hashes it.
- **A forecast trails a write** by about 13–14 s with the default window *(not re-measured)*.
- **The "no fitting in requests" rule needs Celery for writes.** In inline mode the write request computes.
- **Not checked:** the new dashboard states in a real browser (component tests only), and a Redis outage on the live stack.

## Phase 9e — Demo seed safety and a retrain gate that sees feedback

Not tagged. ADR with all measurements: [ADR-0016](adr/ADR-0016-demo-seed-safety-and-feedback-gate.md) (amends ADR-0006 and ADR-0014), plus an amendment to [ADR-0015](adr/ADR-0015-precomputed-forecasts.md).

### What was built
- **Seed safety.** `users.is_demo` (migration 0010) is the only demo identity. `seed-demo`, `reset-demo` and the admin reset refuse an unflagged account. Otherwise they print row counts, need `--yes` or the typed email, and write a verified `pg_dump` to `backups/` before deleting. `mark-demo` adopts an existing account without deleting anything.
- **Retrain gate.** Each corrected merchant's transactions are split by hash into training and held-out parts. Promotion needs a significant gain on the held-out part (one-sided exact test, p < 0.05) and no global regression beyond one bootstrap standard error or 3 points in a class. Fewer than `RETRAIN_MIN_MERCHANTS` (5) corrected merchants: "insufficient feedback".
- **Forecast reads.** Database triggers renew a per-user version token on every write to transactions or splits (migration 0011), so reads reuse the input hash until the data changes.

### Measured (2026-12-12; not re-measured)
- **Seed safety**, on a scratch clone of the development database:
  - an unflagged `demo@example.com` with 2,374 rows was refused, and so was every run without confirmation;
  - a failed backup deleted nothing;
  - a confirmed reset took 3.4 s, and its backup restored to the original counts.
- **Real retrain: rejected.** Held-out corrections 0/6 → 6/6 (p = 0.0156, passed). Global macro-F1 0.995488 → 0.995350 (Δ −0.000139, allowance 0.000101, failed). Production stays on v3.0.
- **Fixture retrain** (made-up data, temporary registry): promoted at p = 0.0039, then rejected on a repeat, rejected with four merchants, and rolled back.
- **Forecast read**, 1,683 rows, p50 / p95: 21.8 / 111.0 ms → 10.2 / 18.1 ms. The trigger adds about 0.6 ms to a one-row write.

### Phase gates (measured 2026-12-12)
- `apps/api`: `pytest` 126 passed; `ruff` and `black --check` clean; `mypy` 0 issues in 89 files. Migrations 0010 and 0011 show no drift on Postgres; 0011 was also downgraded and re-applied.
- `ml`: `pytest ml/tests` 169 passed.
- `apps/web` (regenerated API client only): `vitest` 193 passed, 2 skipped; `tsc --noEmit` and `eslint` clean.

### Deferred & known limitations
- **The development demo account is not flagged yet.** "Enter demo" answers 404 there until its owner runs `cli mark-demo`.
- **The global allowance is strict.** The real candidate failed on 2 of 12,026 validation rows. The rule was fixed before the run and not changed afterwards; whether to relax it is an open decision.
- **The feedback check can overstate the evidence.** In the real run all 6 held-out texts also appeared in the training part, and the 6 merchants are misspellings of 2 brands.
- **Backups are not pruned**, and each contains every account's data.
- **Noisy worker log (already there).** Deleting a transaction right after creating it makes its categorisation task fail with a foreign-key traceback. It was seen during benchmarking and has no effect on data.
- **Not checked:** typing the email at a real terminal prompt (unit-tested with a simulated one), and the admin reset endpoint on the live stack (API tests only).

## Phase 9f — Wallets: funded personas, overdraft rules, page redesign

Not tagged. ADR with the diagnosis and all measurements: [ADR-0017](adr/ADR-0017-wallet-semantics-and-household-transfers.md). This closes 9b item 4 (a persona that balances income and spending), which the completion audit found missing.

### What was built
- **Cause of the negative balances.** The ledger was right. The simulator never moved money between wallets, and its persona spent 48–67% more than it earned *(not re-measured)*.
- **Simulator and replay.** UPI top-ups, ATM withdrawals and a monthly card payment, stored as linked transfer pairs. `balanced` is the default persona; `stretched` shows the overdrawn state and can be chosen in Settings. The three evaluation personas are unchanged.
- **Wallet rules** (migration 0012). Outstanding, over-limit and overdrawn figures from the API; net worth as assets minus liabilities; an optional no-overdraft setting; balance history.
- **Wallets page.** One card structure on an equal-height grid, whole rupees, sparklines, and a net worth tooltip. Utilisation changes state at 80% and 100% with an icon and words.
- **Interactions.** Add, edit, archive and restore; transfer with a live preview and a result showing both linked rows; a page per wallet with its history (chart or table) and transactions. The add-transaction form also warns about a shortfall.
- **Fixed on the way.** Amounts on transfer rows were 12 px out of line with the other rows, in every transaction list.

### Phase gates (measured 2026-12-13)
- `apps/api`: `pytest` 187 passed; `ruff` and `black --check` clean; `mypy` 0 issues in 92 files. Migration 0012 was upgraded, downgraded and re-applied on Postgres.
- `ml`: `pytest ml/tests` 206 passed.
- `apps/web`: `vitest` 226 passed, 2 skipped; `eslint`, `prettier --check`, `tsc --noEmit` and the production build with its size gates pass.
- Playwright on the real stack: `e2e/wallets.spec.ts` 1 passed (create two wallets, transfer, net worth unchanged, overdrawn state). Re-measured on 2026-12-13: passed.
- Screenshots at 1440, 1024 and 390 px, light and dark, in [screenshots/wallets/](screenshots/wallets/): `before`, `after`, `after-stretched`, and `states` (every card state and both dialogs). Retake them with `apps/web/scripts/wallets-shots.mjs`.

### Deferred & known limitations
- **Existing demo data keeps its old balances** until the demo account is reset. A running stack needs migration 0012, which `docker compose up` applies since Phase 9g.
- **Concurrent spends are not locked** (closed in 9g): two simultaneous requests could pass the no-overdraft check together.
- **A wallet's opening balance cannot be edited** after it is created; a correcting transaction is needed.
- **Not run:** a screen reader. The older Playwright review-stack test was run in Phase 9g and passes.

**Status:** Merged into local `main`. Not tagged.

## Phase 9g — Hardening

ADR: [ADR-0018](adr/ADR-0018-hardening-sessions-and-wallet-locks.md) (amends ADR-0002 and ADR-0017). Everything here was measured on 2026-12-13. Not tagged, not pushed.

### What was built
- **Auth limits.** Sign-in and registration count per address and per username; session refresh has its own limit of 60 per minute per session. A visitor without a session gets 204, not a logged 401.
- **Session refresh.** Tabs share one refresh. A rotated token works for another 10 seconds, so a reload during a refresh no longer signs the user out.
- **Wallet locks.** The no-overdraft check and the write happen under a row lock, always taken in the same order.
- **Migrations.** `docker compose up` runs a one-shot `migrate` service that the API and the worker wait for. It only upgrades and refuses migrations that lose data; `AUTO_MIGRATE=false` turns it off.
- **CI.** New jobs: the fast ML tests, the PostgreSQL tests and a gitleaks scan of the whole history.
- **Documentation.** This file, the README and the demo workflow were checked line by line against the code and reports.

### Measured
- **20 page reloads in a row:** 20 × 200. Before: 18 × 200 and 2 × 429.
- **Two spends at once, 20 rounds, a wallet that can afford one:** one accepted and one refused every time. Before: 12 rounds ended below zero. 80 transfers in opposite directions all completed, and both deadlock tests fail when the lock order is removed.
- **One-command start** from a fresh clone: 12 migrations applied, then the API became healthy. A second start applied nothing.
- **Existing database** (a copy with 13,550 transactions, one revision behind): one migration applied; row counts and the sum of all amounts did not change. With `AUTO_MIGRATE=false` the revision did not change.
- **Model evaluations, all run again:** categoriser v3, direction, anomaly and recurring results are identical to the committed reports. The **forecaster report was stale** and has been replaced: sMAPE 69.66% → 62.34%, MASE 0.5674 → 0.6565, coverage 81.6% → 79.5%.

### Phase gates
| Suite | Result |
|---|---|
| `apps/api` | 233 tests: 223 passed on SQLite, the other 10 passed on PostgreSQL. `ruff`, `black --check`, `mypy` (94 files) clean |
| `ml` | `pytest ml/tests`: 206 passed. The CI subset is 178 of them |
| `apps/web` | `vitest`: 230 passed, 2 skipped. `eslint`, `prettier`, `tsc` and the production build with its size gates pass |
| Playwright, real stack | 2 passed (Review Stack, wallets) |

**CI has not run on GitHub for this phase's commits.** The last GitHub run is for the commit "docs: use repo-relative paths in reports and status files"; it passed with the API and web jobs only. The new jobs were run locally with `act`: API, ML and secret scan pass, and the secret scan fails on a planted fake key.

### Deferred & known limitations
- `act` ran the API job with its PostgreSQL on port 55432, because 5432 was in use. Everything else in the job was unchanged.
- The migration check reads SQL. It cannot tell whether a backfilling `UPDATE` is harmful.
- A stolen refresh token can be used for up to 10 seconds after its owner's browser rotates it, without being noticed.
- SARIMA is now slightly ahead of LightGBM on the point forecast (sMAPE 61.66%, MASE 0.6469) but covers 94.6% of days against a target of 80%. The choice of model has not been reopened.
- `ml/` is still not linted in CI: 84 older `ruff` findings.

## Phase 9h — Model health

ADR: [ADR-0019](adr/ADR-0019-model-health-monitoring.md) (amends ADR-0014). Measured on 2026-12-13 on a separate stack with its own database. Not tagged, not pushed.

### What was built
- **Read-only endpoints** under `/api/v1/admin/models`: live versions, retrain history, drift, accuracy on replayed rows, calibration, confidence and per-category results. The admin token sees all accounts, the demo account sees its own rows, and everyone else is refused.
- **Exported evaluations.** The trainer stores each version's predictions and a histogram of its training data beside the manifest. The forecaster, anomaly and recurring models have measured manifests too. Nothing needs a running MLflow.
- **Drift check.** A hand-written PSI over text length, amount, category and confidence, overall and per band, with a limit for sampling noise. A new `beat` service schedules it every 15 minutes; results are stored in `ml_drift_snapshots` (migration 0013).
- **Model health page** for the demo account: model cards with a details drawer, version timeline, confidence histogram, drift chart, replay accuracy, reliability curve, per-category table and confusion matrix. Every chart has a text summary, a table view and keyboard access.
- **Focus fix.** Closing any drawer or dialog in the app now returns the focus to the button that opened it.

### Measured
- **60-day replay** (`salaried` persona, seed 42; 367 rows, 315 scored by the model), replayed demo data only:

  | Band | Rows | Right |
  |---|---|---|
  | High | 126 | 78.6% |
  | Medium (sent to review) | 96 | 63.5%, so 36.5% wrong |
  | Low | 93 | 0% |
  | All | 315 | 50.8% |

- **Drift in that replay:** PSI 0.23 for text length, 1.71 for amount, 1.62 for category and 2.74 for confidence, against a limit of 0.2. The model is shown as "Drifting". *(The reference was rebuilt in 9i; the current figures are there.)*
- **Calibration of v3.0:** ECE 0.0081 on the sealed test (15,710 rows) and 0.0016 on validation (12,026 rows; optimistic, because the confidences were fitted there). It got 98.7% of the sealed test rows right.
- **Speed:** the endpoints answered in 78–439 ms. One drift check took 6–7 s in a fresh worker and 0.6 s in a warm one.
- **Full flow in the browser** (reset, 60-day replay, 19 corrections, retrain, decision on the page): passed in 1.9 minutes; the retrain took about 91 s.

### Phase gates
| Suite | Result |
|---|---|
| `apps/api` | 267 tests: 257 passed on SQLite, the other 10 passed on PostgreSQL. `ruff`, `black --check`, `mypy` (100 files) clean |
| `ml` | `pytest ml/tests`: 214 passed. The CI subset is 185 of them |
| `apps/web` | `vitest`: 242 passed, 2 skipped. `eslint`, `prettier`, `tsc` and the production build with its size gates pass |
| Playwright, real stack | `model-health.spec.ts` passed. The other flows were not run again |

**CI has not run on GitHub for this phase's commits.**

### API fields that are missing
Nothing is filled in for these. The page says what is missing and why.

| Missing | Reason |
|---|---|
| Trained date of the forecaster, anomaly and recurring models | The forecaster is fitted per user; the other two are fixed rules |
| Data hashes of those three models | They have no training files; their manifests hold hashes of the code instead |
| Thresholds version of the forecaster | It has no thresholds file |
| Drift, confidence, calibration and accuracy for those three models | They store no prediction per transaction |
| p-value of the oldest retrain | The gate of that time did not compute one |
| Drift and confidence right after a promotion | The new version has not categorised anything yet |
| Accuracy on transactions that were not replayed | Their true category is unknown |

The trained date of v3.0 is the date of its model file, because it was trained before MLflow was in use.

### Deferred & known limitations
- **The retrain gate can decide the same corrections both ways** (fixed in 9i). Two replays with the same 19 corrections gave one promotion (macro-F1 change 0) and one rejection (−0.000101, allowance 0.000095). Which corrections are held out depends on transaction IDs, and those are new in every replay. The gate was not changed in this phase.
- The whole API suite cannot run on PostgreSQL: 12 older tests rely on triggers that only the migrations create there. CI runs the `postgres` tests only, and they pass.
- The end-to-end flow wipes the demo account and can promote a model, so it runs on a throwaway stack and not in CI.
- Drift shows that the input changed, not that the model got worse. It triggers no retrain.

## Phase 9i — Evidence and fresh clone

ADR: [ADR-0020](adr/ADR-0020-audit-log-stable-gate-and-fresh-clone.md) (amends ADR-0016 and ADR-0019). Measured on 2026-12-13. Not tagged, not pushed. No threshold and no review policy was changed.

### What was built
- **Audit log.** Append-only table (migration 0014) for corrections, retrain decisions, rollbacks, demo resets, wallet changes and failed sign-ins, each with a request ID. `GET /api/v1/admin/audit` is read-only and shown on the Model health page.
- **Stable retrain gate.** Held-out corrections are chosen by a hash of merchant, corrected category and text, no longer by transaction ID.
- **Comparable drift reference.** Built from household spending at the merchants the model was trained on.
- **One setup command** for a fresh clone: `docker compose run --rm trainer python -m ml.registry.setup`.
- **Documents:** [ML_EVIDENCE.md](ML_EVIDENCE.md), [RESUME_NUMBERS.md](RESUME_NUMBERS.md), [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

### Measured
- **Same corrections, same decision.** 19 corrections from 6 merchants, replayed twice with new transaction IDs: both times 12 for training and 7 held out, p = 0.015625, macro-F1 change −0.000080 with 0.000058 allowed, so **rejected** by 0.000022.
- **Drift before and after the new reference** (60-day replays; limit 0.2):

  | Persona | Text length | Amount | Category | Confidence |
  |---|---|---|---|---|
  | Default | 0.23 → 0.13 | 2.39 → 0.07 | 1.92 → 1.04 | 3.12 → 2.47 |
  | `salaried` | 0.19 → 0.08 | 1.35 → 0.20 | 1.92 → 0.96 | 3.02 → 2.33 |
  | `stretched` | 0.23 → 0.13 | 2.62 → 0.07 | 1.92 → 1.04 | 3.12 → 2.47 |

  A control replay with known merchants only gives 0.04, 0.07, 0.17 and 0.03 with the new reference, so no alert. "Drifting" still holds for the replays, because of category and confidence.
- **Wrong automatic predictions** (`salaried`, 60 days): 27 of 126. All 27 came from unseen merchants, and the unseen-merchant review rule fired for none. Most had an unseen score of exactly 0.50; the rule needs more. With the default persona: 21 wrong, 21 unseen, 0 stopped. The rule fired for 82 of 96 medium and 92 of 93 low predictions.
- **Anomaly detection** was run again at the committed thresholds: the report is byte-identical (57.0% of events found, 0.40 false alerts per user and month). `odd_hour` is now marked "not reliably detected" (0 of 41).

### Phase gates (2026-12-14)
| Suite | Result |
|---|---|
| `apps/api` | 285 tests: 274 passed on SQLite, the other 11 passed on PostgreSQL |
| `ml` | 221 tests: 220 passed in the full run. The last one needed the new setup script on its exemption list, and passed after that |
| `apps/web` | `vitest`: 243 passed, 2 skipped. `eslint`, `prettier`, `tsc` and the production build with its size gates pass |
| Fresh clone | `docker compose --profile web up --build -d` with an unchanged copy of `.env.example`: all services started, API and web page answered |

### Deferred & known limitations
- **`ml.registry.setup` has not been run on a fresh clone**, so a filled Model health page there is not proven.
- **Demo steps 3 to 17 and their Playwright test have not been run** as one sequence ([DEMO_SCRIPT.md](DEMO_SCRIPT.md)).
- The other Playwright tests were not run again.
