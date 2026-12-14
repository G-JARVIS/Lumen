# Lumen — Completion Audit

- **Date:** 2026-12-12
- **Commit audited:** `eb1cb8f` (`main`, same as `origin/main`, clean working tree)
- **Scope:** this file is the only change. No code was modified.

## How this was checked

| Label | Meaning |
|---|---|
| **verified** | I read the code, or ran the command, in this audit. |
| **reported** | The figure comes from a committed report, ADR or `PHASE_STATUS.md`. I read it but did not re-run it. |
| **unverified** | I found no evidence in code or in a run. |

**What "the plan" means here.** The repo has no single plan document. I used the page and feature list from the audit request, checked against three sources:

- the shell navigation in `docs/design/DESIGN_DIRECTION.md` §7, which lists Reports and Model health;
- the README roadmap;
- the deferred items in `PHASE_STATUS.md` and the ADRs.

### Commands run in this audit

| Command | Result |
|---|---|
| `apps/api`: `pytest` (REDIS_URL unset) | **73 passed**, 5 warnings, 9 min 05 s |
| `apps/api`: `ruff check src tests` | clean |
| `apps/api`: `black --check src tests` | 101 files unchanged |
| `apps/api`: `mypy src` (strict override on `domain`/`services` in `pyproject.toml`) | 0 issues in 74 files |
| `ml`: `pytest ml/tests` | **138 passed**, 8 min 20 s |
| `ml`: `ruff check .` | **80 errors** (66 E501, 11 I001, 2 B905, 1 UP012) |
| `ml`: `black --check .` | 64 files unchanged |
| `ml`: `mypy --strict models/anomaly models/recurring` | 0 issues in 12 files |
| `ml`: `mypy --strict .` | **30 errors in 14 files** |
| `apps/web`: `npm test` | 9 files, **183 passed, 2 skipped** |
| `apps/web`: `npm run typecheck` and `npm run lint` | clean |
| GitHub Actions API, latest run | `CI` on `eb1cb8f`: **success**. Both jobs and every step passed. It is the only run on record. |
| Live Compose stack (already running) | `GET /health` → 200; `alembic current` → `0007_import_batch_progress (head)` |
| Regex secrets scan over all 45 commits of `main` | 0 hits (details in §4) |

### Not run in this audit (status: unverified)

- Playwright E2E (`npm run e2e`)
- the smoke script (`apps/web/scripts/smoke.mjs`)
- Lighthouse
- `npm run build` locally. CI ran it successfully at `eb1cb8f`.
- every ML evaluation script (`ml.models.*.evaluate`, `eval_v3`, `eval_direction`)

---

## 1. Pages

The routes are defined in `apps/web/src/app/routes.tsx`. All endpoints listed are under `/api/v1`.

| Page | Status | File | Endpoints it uses (verified from hooks) | What is missing |
|---|---|---|---|---|
| Dashboard | **done** | `apps/web/src/pages/DashboardPage.tsx` | `GET /analytics/summary`, `/analytics/monthly-trend`, `/analytics/daily`, `/ml/forecast`, `/budgets`, `/ml/budget-risk`, `/transactions`, `/categories`, `/wallets`, `/insights`, `/ml/review-queue` (via `ReviewPanel`); `POST /ml/feedback`, `/ml/feedback/{id}/undo`, `/insights/{id}/feedback` | No net-worth sparkline (no history endpoint). HealthScore was dropped (ADR-0011). The design's "Upcoming bills" panel is not on the dashboard. |
| Wallets | **partial** | `apps/web/src/pages/WalletsPage.tsx` | `GET /wallets` | **Read-only.** No create, edit, archive or transfer. `useTransfer`, `useTransferPreview` and `useUpdateWallet` exist in `lib/queries/core.ts` but nothing imports them. `useCreateWallet` is used only by Onboarding, so the UI cannot add a second wallet. |
| Transactions | **partial** | `apps/web/src/pages/TransactionsPage.tsx`, plus `shell/AddTransactionSheet.tsx` | `GET /transactions` (cursor), `/categories`, `/wallets`; `POST /transactions` (sheet); feedback endpoints | No edit, delete or detail view. `useUpdateTransaction`, `useDeleteTransaction` and `useTransaction` are unused. No splits or tags in the UI. No `needs_review` filter (API gap). |
| Budgets | **partial** | `apps/web/src/pages/BudgetsPage.tsx` | `GET /budgets`, `/ml/budget-risk`, `/categories`; `POST /budgets` | No edit or delete UI (`useUpdateBudget` and `useDeleteBudget` are unused). Rollover is always sent as `false`. |
| Goals | **partial** | `apps/web/src/pages/GoalsPage.tsx` | `GET /goals`; `POST /goals`, `/goals/{id}/contributions` | No edit, delete or contribution history (`useUpdateGoal` and `useGoalContributions` are unused). |
| Recurring | **done** | `apps/web/src/pages/RecurringPage.tsx` | `GET /recurring/detected`; `POST /recurring/{id}/confirm`, `/recurring/{id}/reject` | No undo (API gap). |
| Analytics | **done** | `apps/web/src/pages/AnalyticsPage.tsx` | `GET /analytics/flows`, `/analytics/daily`, `/analytics/category-breakdown`, `/analytics/monthly-trend` | `monthly-trend` buckets by UTC month (known gap). |
| AI Insights | **done** | `apps/web/src/pages/InsightsPage.tsx` (route `/insights`) | `GET /insights`; `POST /insights/{id}/feedback` | No undo (API gap). |
| Reports | **missing** | — | No route and no API endpoint | Listed in the DESIGN_DIRECTION §7 nav. |
| Model Health | **missing** | — | No route. No API endpoint exposes model version, band mix or feedback rates. | Listed in the DESIGN_DIRECTION §7 nav. |
| Settings | **partial** | `apps/web/src/pages/SettingsPage.tsx` | `GET /auth/me`, `GET /imports/{id}`; `POST /demo/simulate` (**dev builds only**, `import.meta.env.DEV`) | Has profile (read-only), theme and sign-out. No timezone, password change, data export or account deletion. |
| Help | **missing** | — | — | No route or page. |
| Login / Register | **done** | `apps/web/src/pages/auth/LoginPage.tsx`, `RegisterPage.tsx`, `AuthLayout.tsx` | `POST /auth/login`, `/auth/register`, `/auth/refresh`, `/auth/logout` (via `lib/api/client.ts`) | — |
| Onboarding | **partial** | `apps/web/src/pages/OnboardingPage.tsx` | `GET /wallets`; `POST /wallets` | One step only ("Step 1 of 1": first wallet). No timezone, import or demo choice. |

**Shell (verified).** Sidebar and bottom tabs (`shell/nav.ts`), command palette, notifications popover (`GET /notifications`, `PATCH /notifications/{id}/read`), user menu, and `ImportWatcher` (polls `GET /imports/{id}`).

**API endpoints with no UI caller (verified against `schema.d.ts` and the hooks):**

- `/ingestion/csv/upload`, `/csv/preview`, `/csv/confirm`
- `/ingestion/sms`
- `/demo/stream`
- `/ml/categorize`
- `/wallets/{id}/transfer` and `/transfer/preview`
- `DELETE` on wallets, budgets, goals, contributions and transactions
- `PATCH` on wallets, budgets, goals and transactions

---

## 2. Features

| Feature | Status | Evidence (verified) |
|---|---|---|
| Multi-wallet transfers | **API implemented and tested; no UI** | `POST /wallets/{id}/transfer` and `/transfer/preview` (`api/routes/wallets.py`). Tests: `test_wallets_and_transfers.py::test_transfer_preview_and_atomic_execution`; Hypothesis invariants in `test_invariants_hypothesis.py` (net worth unchanged, deleting one leg deletes both); cross-user transfer in `test_isolation.py`. The web hooks exist but are unused. |
| CSV import wizard | **API implemented and tested; no UI wizard** | Upload, preview and confirm routes in `api/routes/ingestion.py`. Tests: `test_csv_upload_preview_confirm_and_idempotent_reupload`, `test_csv_preview_caps_at_20_rows`, `test_ingestion_hands_each_batch_to_one_background_job`. The web app has no CSV code; the only "CSV" strings are in empty-state copy. |
| Simulator | **implemented and tested** | `POST /demo/simulate` → 202 plus async batch (`test_import_batches.py`, `test_demo_simulate_30_days_across_wallets_and_stream`). The UI has it in dev builds only (Settings, command palette). **The API endpoint is not gated by environment**: any signed-in user in any environment can call it. |
| Live stream | **implemented only (API); no UI** | `GET /demo/stream` (SSE) emits generated rows **without storing them** (`api/routes/demo.py:59-101`). One test checks 3 events and 403 when disabled. No `EventSource` in the web app. |
| Review queue and Review Stack | **implemented and tested** | `GET /ml/review-queue`; `components/widgets/ReviewStack.tsx`, `components/ai/ReviewPanel.tsx`. Tests: `components/ai/review.msw.test.tsx`. The Playwright `e2e/review-stack.spec.ts` was reported passing in Phase 9 but not run here. |
| Feedback and undo (categories) | **implemented and tested** | `POST /ml/feedback`, `/ml/feedback/{id}/undo`. Tests: `test_ml_feedback_undo.py` (idempotent double submit, undo restores override and seen merchant, superseded → 409, user B cannot undo A's answer → isolation). |
| Feedback and undo (insights, recurring) | **feedback implemented and tested; undo missing** | `test_insight_feedback_is_idempotent_and_scoped_to_owner`, `test_recurring_confirm_reject_and_user_isolation`. No undo endpoint. |
| Forecast and budget risk | **implemented and tested** | `GET /ml/forecast`, `/ml/budget-risk`. Tests: `test_forecast_endpoints.py` (cold start, caching, invalidation, isolation), `test_budget_writes_invalidate_budget_risk_cache_per_user`. **Design issue, verified by reading:** `LightGBMForecaster.forecast()` (`ml/models/forecaster/lgbm_model.py:63-130`) fits 3 to 5 LightGBM models per series on every cache miss. `ForecastService.get_forecast` calls it synchronously for the total and for every category, inside the async request (no thread offload). This conflicts with AGENTS.md §5 ("never train models inside API request handlers"), and blocks the event loop. The latency on a real user has not been measured. |
| Anomaly and recurring insights | **implemented and tested** | `services/insight_service.py`, `services/import_processing_service.py`. Tests: `test_insights_and_recurring.py`, `test_alert_cap_event_day.py`, `test_pipeline_ordering.py`, `test_recurring_upsert_race.py`, `test_import_batches.py` (equivalence of batch and per-transaction processing). |
| Data export | **missing** | No route, service or UI. It is a README roadmap item. |
| Account deletion | **missing** | No route, service or UI. It is a README roadmap item. |
| Audit log | **missing (table only)** | The `audit_log` table (migration `0001`) and `AuditLogModel` (`repositories/models.py:423`) exist. **Nothing writes to or reads from them.** The only other "audit" is undone feedback rows kept for audit. |

**Isolation-test coverage (verified by grep for second-user checks).** Covered:

- wallets, transactions, budgets, goals, contributions and transfers (`test_isolation.py`)
- ML predictions, feedback and undo
- insights and recurring
- imports
- analytics daily and flows
- forecast and budget risk
- SMS

**No cross-user test found** for notifications (`GET /notifications`, `PATCH /notifications/{id}/read`) or custom categories. That is a gap against AGENTS.md §4.

---

## 3. ML

### 3.1 Categoriser (TF-IDF + LinearSVC, `model_a_v3.joblib`, thresholds v3.1)

**Verified:**

- The live API loads `model_a_v3.joblib` from the configured path (`core/config.py:49`). API log: `Loaded ML categorizer transaction_categorizer (v3.0)`.
- The live DB has 12,924 `ml_predictions` rows, all from `v3.0`.

**Evaluated with measured results (reported; data that is not purely simulator):**

- `ml/reports/categorizer_v3_eval.md`, measured 2026-12-10 on the sealed `final_test.parquet`:

  | Slice | Macro-F1 (95% CI) |
  |---|---|
  | Full | 0.9900 (0.9864–0.9926) |
  | `india_like` | 0.9947 |
  | `india_like` non-simulator (1,855 rows) | 0.9979 (0.9961–0.9991) |
  | 50 held-out merchants | **0.5990** (0.4353–0.6555) |

- Latency, batch of 1: median 7.04 ms, p95 18.29 ms. Size: 11.77 MiB.
- Review policy on held-out merchants: auto-apply 54.5% at precision 0.8502.
- A minus B, macro-F1 on held-out merchants: +0.0327 (CI −0.0508 to +0.1197), so the two are statistically tied.

**Evaluated on synthetic data only (reported):**

- `final_test` simulator slice: macro-F1 0.9939.
- Direction-aware persona stream (`categorizer_direction_eval.md`, 30 simulated users, 11,666 rows):
  - credits labelled as spending: 27/150 → 0/150;
  - macro-F1: 0.5239 → 0.5644.
- Frozen and validation sets "after direction" use the **gold label as direction**. That makes them an upper bound, not a measurement.

**Unverified:**

- Own-data evaluation. `ml/data/own_eval/my_transactions.csv` has 2 data rows (the kit asks for 100–200), and `ml/reports/own_eval_errors.csv` is header-only.
- The real-world accuracy claim in general. The model card says "do not claim real-world accuracy".
- The gated retraining Celery task `lumen.ml.retrain_categorizer` (`workers/ml_tasks.py:103`). Its gate is unit-tested (`ml/tests/test_retrain_gate.py`), but nothing schedules it (no beat schedule), and an end-to-end run on DB feedback has not been seen.
- The Phase 6 acceptance run. It is listed as outstanding, and its definition is not written anywhere in the repo.

### 3.2 Forecaster (LightGBM quantile + CQR, cold-start moving average)

- **Measured results on real data:** none.
- **Synthetic only (reported):** `ml/reports/forecaster_comparison.md`. Rolling-origin CV on 3 simulator personas, 1 seed each, 21 folds:
  - LightGBM: sMAPE 69.66%, MASE 0.5674, P10–P90 coverage 81.6% (target 80%), 165.8 ms average latency (corrected 2026-12-13: these figures were stale; the code gives 62.34%, 0.6565 and 79.5%);
  - category level for `salaried`: Food & Dining coverage 73.3%, below target.
- **Unverified:**
  - how this behaves for real users;
  - per-request latency in the API (see §2: it fits per request);
  - the effect of UTC-day bucketing versus local days (ADR-0011, deferred);
  - Monte Carlo budget-risk calibration. I found no evaluation of `exceed_probability` against outcomes.

### 3.3 Anomaly (Frugal Union: z-score + duplicate + velocity; config v1.0, `zscore_threshold=11.23`, `duplicate_min_amount_minor=50000`)

- **Measured results on real data:** only the Kaggle `creditcard.csv` benchmark. PR-AUC was 0.0282 for Isolation Forest and 0.7683 for logistic regression. It uses PCA features and is not Lumen's detector.
- **Synthetic only (reported):** latest is PHASE_STATUS 8c, 90 held-out simulated users, decided in [ADR-0010](adr/ADR-0010-pipeline-ordering-event-day-cap-and-eval-safety.md). At production thresholds, after the Rs 500 floor:

  | Measure | Value |
  |---|---|
  | Event recall | 57.0% (49.2–64.4%) |
  | FP / user / month | 0.40 |
  | `amount_spike` recall | 100% |
  | `burst_small` recall | 100% (partly by construction) |
  | `duplicate_charge` recall | 50.0% |
  | `new_merchant_large` recall | 29.2% |
  | `odd_hour` recall | **0.0%** |

  - 12-user replay: 46 insights, 22 false, 19 of the 22 on fuel.
- **Unverified:**
  - all real-data precision and recall;
  - the benefit of the duplicate floor;
  - the proposed fuel-aware baseline (not implemented: no "fuel" in `ml/models/anomaly` or `ml/config`).

**Stale documents (verified by reading).** `ml/model_cards/anomaly.md` and ADR-0008 still quote the Phase 8 numbers:

- PR-AUC 0.3562;
- FP/user/month 1.62–1.93;
- event recall 67.7%.

The 8c re-measurement superseded them. The card does not mention the 8b gating or the 8c duplicate floor.

### 3.4 Recurring (algorithmic detector, config v1.0)

- **Measured results on real data:** none. MoneyData is "N/A (deferred)" in `ml/reports/recurring_evaluation.md`.
- **Synthetic only (reported):** 30 simulated users. Precision 100.0% (98.4% before 8b), recall 100.0%, next-date MAE 0.00 days.
- **Unverified:** real-data behaviour, including irregular or bi-monthly renewals with more than 15 days of drift, which the model card says may be missed.

### 3.5 Every deferred item in `PHASE_STATUS.md`, with current state

| # | Deferred item (phase) | State at `eb1cb8f` |
|---|---|---|
| 1 | Real-data validation / MoneyData (8, 8b, 8c) | **Open.** `ml/data/raw/moneydata/` absent (verified: `ml/data/raw/` holds `arunagirinathan…` and `creditcard`). |
| 2 | Synthetic anomaly labels only (8) | **Open.** |
| 3 | `odd_hour` recall 0–2.4% (8, 8b, 8c) | **Open.** No detector feature. |
| 4 | Fuel false alarms, needing a merchant-group baseline (8b, 8c) | **Open.** Not implemented (verified). |
| 5 | Phase 6 acceptance run (8b, 8c) | **Open.** Undefined in the repo. |
| 6 | Own-data categoriser evaluation (8b, 8c) | **Open.** 2 rows, not run (verified). |
| 7 | Anomaly eval overwriting configs (8b) | **Closed** in 8c (`ml/output_guard.py`, `test_eval_output_safety.py`, which passes in today's 138). |
| 8 | Daily cap keyed on wall-clock day (8b) | **Closed** in 8c (`test_alert_cap_event_day.py`). |
| 9 | Categorise-versus-analyse ordering (8b) | **Closed** in 8c (`test_pipeline_ordering.py`). |
| 10 | API black drift (8b) | **Closed.** `black --check` clean today. |
| 11 | Duplicate floor halves recall (8c) | **Open.** Floor still 50000 (verified in YAML). |
| 12 | `new_merchant_large` 29.2% (8c) | **Open.** |
| 13 | Equal-budget table caveat (8c) | **Open** (documentation caveat). |
| 14 | `mypy --strict ml/` errors (8c: 24 in 11 files) | **Open, and worse: 30 errors in 14 files** (verified). |
| 15 | ML ruff debt (8c: 82) | **Open: 80** (verified). |
| 16 | Tracked `ml/mlflow.db` / `mlruns/` | **Closed.** Ignored and untracked at HEAD (`git ls-files` → 0; `.gitignore:56-59`). |
| 17 | Bulk import holds the request open (9) | **Closed** in 9b (ADR-0013 §2; `test_import_batches.py`). |
| 18 | Categoriser labels income as expense (9) | **Mitigated** in 9b at inference only. Retraining with direction is still open. |
| 19 | Simulator persona spends more than it earns (9) | **Open.** Personas unchanged (`ml/data/simulator.py:15-18`: student, salaried, freelancer). |
| 20 | Auth rate limit shared by `/auth/refresh` (9) | **Open.** `/auth/refresh` still has `Depends(rate_limit_auth)` (`api/routes/auth.py:102`). Limit 10 per 60 s. |
| 21 | API gap: no `timezone` on `/auth/me` | **Open** (verified). |
| 22 | API gap: no net-worth history | **Open** (verified). |
| 23 | API gap: no `needs_review` filter on `/transactions` | **Open** (verified). |
| 24 | API gap: no undo for insight or recurring answers | **Open** (verified). |
| 25 | API gap: `monthly-trend` by UTC month | **Open.** `analytics_repo.py:142` uses `strftime("%Y-%m")` on the stored timestamp. |
| 26 | Mobile Lighthouse about 50 on the dashboard (9) | **Open.** Unverified today. |
| 27 | Money River scrolls sideways at 390 px (9) | Accepted by design. |
| 28 | Playwright not in CI (9) | **Open** (verified in `ci.yml`). |
| 29 | HealthScore dropped (9) | **Open.** No source. |

### 3.6 Every "not measured" figure found

- The duplicate floor's benefit: "unmeasured until there is real data" (8c).
- The fuel-aware baseline: proposed, never evaluated.
- Any threshold re-tune of `zscore_threshold`: re-tune not decided. The 4.72 seen in 8b was never evaluated.
- `odd_hour` was "not re-measured in 8b". It was later measured at 0.0% in 8c.
- MoneyData precision, recall and next-date MAE: N/A.
- Categoriser accuracy on the owner's own transactions.
- Categoriser frozen and validation results "after direction": an upper bound, not a measurement.
- Forecaster on real users, and the UTC-versus-local-day effect on its inputs.
- Budget-risk probability calibration.
- Forecast latency in the API on a cache miss with N categories.
- The real-world anomaly prevalence. The synthetic prevalence is 2.19%, and FP/user/month is called "the most transferable metric".
- Phase 6 acceptance run.
- **Process gap:** PHASE_STATUS has no Phase 9b section. The 9b figures exist only in ADR-0013 and the README.

---

## 4. Ops

| Area | Status | Evidence |
|---|---|---|
| CI status | **Green at HEAD** (verified) | GitHub Actions `CI` run on `eb1cb8f`: success, the only run recorded. API job: ruff, black, mypy, pytest. Web job: eslint, prettier, typecheck, vitest, build with fixture and size gates. |
| CI coverage gaps | **verified** | No ML job, so the 138 ML tests, ML ruff and ML mypy never run in CI. No secrets scan. No Playwright. No Docker build. No `alembic upgrade` check against Postgres (API tests use SQLite). |
| Secrets scan | **Clean (regex only)** (verified) | No scanner installed (gitleaks, trufflehog, detect-secrets all absent). A regex scan over all added lines in 45 commits found 0 matches for AWS, GitHub, Slack, OpenAI or Anthropic `sk-`, Google API, PEM private key, JWT or Stripe patterns. The secret-like strings are test passwords, the test JWT key and the `.env.example` placeholder. The only sensitive filename ever added is `.env.example`. 6 added lines contain absolute paths into the developer's home folder (local-file links in `PHASE_STATUS.md` and the forecaster model card): personal paths, not secrets. *(Since made repo-relative.)* |
| Docker Compose health | **Healthy now** (verified) | `lumen-api`, `lumen-postgres` and `lumen-redis` are healthy with 0 restarts. `lumen-worker` is running but **has no healthcheck**; its log ends with `celery@… ready`. `GET /health` → 200. Migrations at head `0007`. The 60-day and 90-day E2E smoke gates are reported, not re-run. |
| MLflow registry | **Exists locally; not connected to serving** (verified) | `ml/mlflow.db` (read-only query): one registered model, `lumen-categorizer-model-a`, versions 1–3, all `READY`, stage `None`, no aliases, 28 runs. The forecaster, anomaly and recurring models are not registered. The API ignores MLflow: it loads `ml_model_artifact_path` directly, and the live DB's `model_versions` table is **empty**. Binaries and stores are gitignored, so a fresh clone falls back to the rules categoriser (README). |
| Drift monitoring | **missing** (verified) | No drift, PSI or monitoring code in `apps/api/src` or `ml/` (the only hit is date drift inside `ml/models/recurring/evaluate.py`). No scheduled job, metrics endpoint or dashboard. |
| Deployment readiness | **Not ready** (verified) | See the list below. |

**Why deployment is not ready (all verified by reading):**

- `infra/` contains only a README.
- No production compose file, IaC or hosting config.
- `apps/api/Dockerfile` installs `.[dev]` in editable mode.
- `apps/web/Dockerfile` runs `npm run dev`. There is no static build or server.
- `jwt_secret_key` has a hard-coded default (`core/config.py:35`), with no check that refuses it when `APP_ENV=production`.
- `refresh_cookie_secure` defaults to `False`.
- `/docs` is always on.
- `demo_stream_enabled` defaults to `True`.
- `POST /demo/simulate` is not gated.
- A "hosted demo deployment" is an unchecked README roadmap item.

### Documentation drift found during the audit (verified)

- **README Phase 9b row** claims "auth rate limits, demo personas". ADR-0013 has only §1 (direction) and §2 (async import); the refresh rate limit is unchanged and the personas are unchanged.
- **README Getting started** says the Simulate action is "on the dashboard". It is in Settings and the command palette, in dev builds only.
- **PHASE_STATUS** ends at Phase 9 ("waiting for the owner's review before tagging `phase-9-done`"), yet the tag `phase-9-done` exists.
- **Model cards** for anomaly and categoriser (first section, bands 0.98/0.85) are stale (see §3).

---

## 5. Plan to finish

Sizes are in working sessions of the length used for Phases 8b–9b. They assume each item ends with the phase gate: tests, linters and an ADR.

### Must-have

These are needed before calling the project complete against AGENTS.md and its own claims.

| Order | Item | Why | Size |
|---|---|---|---|
| 1 | **Make the docs true.** Add a PHASE_STATUS 9b section. Fix the README 9b row and the Simulate instructions. Refresh the anomaly and categoriser model cards and the ADR-0008 numbers. Remove the absolute local-file links. | Claims currently exceed the code, which costs most credibility in a portfolio review. | 0.5 |
| 2 | **CI completeness.** Add an ML job (pytest, ruff, `mypy --strict` on anomaly and recurring), a secrets scan, and a worker healthcheck in Compose. | 138 ML tests never run in CI. The secrets scanner is a new tool, so per AGENTS.md §1 it needs your approval. | 0.5 |
| 3 | **Production config guards.** Refuse the default JWT secret in production, make secure cookies follow the environment, gate `/demo/simulate`, `/demo/stream` and `/docs` by environment, and give `/auth/refresh` its own rate limit (closes 9b item 3). | Cheap, and blocks any deployment. | 0.5–1 |
| 4 | **Forecaster off the request path.** Either precompute per user in the worker after imports and transaction events and serve the cache, or keep fit-at-inference but run it in a thread and record the exception in an ADR. | It conflicts with AGENTS.md §5 and blocks the event loop. The choice is yours. | 1 |
| 5 | **Account data rights.** `GET /account/export` (JSON/CSV of every user-owned table), `DELETE /account` (cascade plus refresh-token revocation), isolation tests, and Settings UI. | It is a planned feature and on the roadmap. | 1.5 |
| 6 | **Audit log writes.** Record login, refresh-reuse revocation, export, deletion, feedback, undo and imports. Add a read endpoint scoped by user. | The table exists but is dead. | 1 |
| 7 | **Ledger-management UI.** Add wallet, transfer dialog (hooks already exist), edit and archive wallet; edit and delete transaction; edit and delete budget and goal. | The core finance features exist only in the API. Today a user cannot add a second wallet or move money. | 1.5 |
| 8 | **CSV import wizard.** Upload → column mapping → 20-row preview with duplicates → confirm → existing `ImportWatcher` toast. | The planned feature. The API is done and tested. | 1.5 |
| 9 | **Missing isolation tests** for notifications and custom categories. | AGENTS.md §4. | 0.25 (fold into 6) |

**Must-have total: about 8–9 sessions.**

### Should-have

| Order | Item | Size |
|---|---|---|
| 10 | **Model Health page and API.** Active model and version, band mix over time, confidence distribution, correction rate from `ml_feedback`, insight "not useful" rate, forecast coverage on elapsed days. Also link `model_versions` and the MLflow registry to what is served. | 2 |
| 11 | **Drift monitoring** on top of 10: a weekly job computing PSI on confidence and band shares and the correction-rate trend, with a threshold that raises a notification. | 1 |
| 12 | **Close the API gaps:** `timezone` on `/auth/me` (plus a Settings control), the `needs_review` filter, `monthly-trend` by local month, and undo for insight and recurring answers. | 1 |
| 13 | **Fuel-aware anomaly baseline,** with validation-user evidence and a held-out re-evaluation through `output_guard`. Decide on the duplicate floor in the same pass. | 1 |
| 14 | **Own-data categoriser evaluation.** You label 100–200 rows; running `eval_own` once takes 0.25. Define and run the Phase 6 acceptance run, or retire it. | 0.5 plus your labelling time |
| 15 | **Deployment.** Production Dockerfiles (non-dev API install, static web build behind a server), a production compose file or host config, a migrations step, and a hosted demo with the simulator enabled for a demo account only. | 2 |
| 16 | **Reports page:** monthly statement by category and wallet, CSV/PDF download. It can reuse the export service from item 5. | 1.5 |
| 17 | **Onboarding** (timezone, choose import or simulate) and a **Help** page (keyboard shortcuts, what the AI bands mean, data sources). | 1 |

**Should-have total: about 10 sessions.**

### Nice-to-have

| Item | Size |
|---|---|
| Live stream in the UI. This needs a decision first: should streamed rows be ingested? Today they are not stored. | 1 |
| Demo personas that balance income and spending (9b item 4) | 0.5 |
| Playwright in CI using Compose service containers | 1 |
| ML lint and type debt (80 ruff, 30 mypy-strict) | 1 |
| `odd_hour` feature, and Isolation Forest for `new_merchant_large` (re-evaluate the Full Union FP cost) | 1–2 |
| Mobile Lighthouse work on the dashboard (render delay) | 1 |
| Net-worth history endpoint and sparkline; HealthScore, if a defensible definition exists | 1 |
| Retrain the categoriser with direction as a feature. This needs datasets that record direction. | 2+ |
| MoneyData or other real-data validation for recurring and anomaly. This depends on getting consented data. | unknown |
| Shared and family wallets (roadmap) | 3+ |

### Recommended order

1. **Steps 1 → 2 → 3.** One session: docs, CI and guards. This makes everything after it safer to ship.
2. **Step 4** (forecaster decision), because it changes the worker design that steps 5 and 8 also touch.
3. **Steps 7 → 8.** User-visible core: wallets, transfers and the CSV wizard.
4. **Steps 5 → 6 (with 9).** Data rights and audit log, built together: the export and deletion are the first audit events.
5. **Steps 10 → 11 → 12 → 13 → 14.** ML credibility: model health, drift, API gaps and the false-alarm fix.
6. **Steps 15 → 16 → 17.** Deploy, then Reports and Help.
7. Nice-to-haves as time allows.
