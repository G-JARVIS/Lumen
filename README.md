# Lumen

**Lumen is a personal finance manager for Indian users. It categorises spending, forecasts the month ahead and flags unusual charges, on top of an exact integer ledger.** It is a portfolio project: a React app, a layered FastAPI backend and an offline machine-learning workspace.

**The demo data is simulated and replayed from held-out public datasets. There is no real bank data.**

| Dashboard | Wallets |
|---|---|
| ![Dashboard: net worth, spending forecast and budgets](docs/screenshots/readme/dashboard.png) | ![Wallets: bank account, UPI, credit card and cash, with balances and trends](docs/screenshots/readme/wallets.png) |

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/license-All%20Rights%20Reserved-red)

## How to run

You need Docker with Docker Compose, Node.js 22, and about 3.5 GB of disk for the images, plus several GB for the build cache and the training data.

1. **Create `.env`.** Copy the example, generate a signing key, and put it in `.env` as `JWT_SECRET_KEY`, in place of the placeholder:

   ```bash
   cp .env.example .env
   python -c "import secrets; print(secrets.token_urlsafe(64))"
   ```

2. **Start the services**, and wait until `docker compose ps` shows `lumen-api` as healthy. The first start builds the images, which can take several minutes.

   ```bash
   docker compose up --build -d
   ```

3. **Build the model files.** They are not in Git. This command downloads the public training data, trains the categoriser, registers it in MLflow and writes the evaluation files for the Model health page. Then restart the services that use them.

   ```bash
   docker compose run --rm trainer python -m ml.registry.setup
   docker compose restart api worker trainer
   ```

   Until then, categorisation uses a small set of merchant rules. One of the three datasets (`mitulshah/transaction-categorization`) needs a free Hugging Face account: accept its terms there and set `HF_TOKEN` in `.env`. Without it the command trains on the other two, says so, and gives a different model from the one measured here.

4. **Create the demo account** and replay 60 days into it:

   ```bash
   docker compose exec api python -m lumen_api.cli seed-demo --replay-days 60
   ```

5. **Start the web app**, open `http://localhost:5173` and choose **Enter demo**:

   ```bash
   cd apps/web && npm install && npm run dev
   ```

To start the demo over, run the command below. It shows what it will delete, asks for confirmation and writes a database backup to `backups/` first. `--yes` skips the question, not the backup.

```bash
docker compose exec api python -m lumen_api.cli reset-demo --yes
```

API docs are at `http://localhost:8000/docs` and the MLflow UI at `http://localhost:5000`. A tour is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

**Checked on a fresh clone (2026-12-14):** all services started and the API and the web page answered, with the web app in Docker (`docker compose --profile web up --build -d`). Steps 3 and 4 have not been run on a fresh clone yet.

## The data

**All data is simulated, or replayed from held-out public datasets. There is no real bank data.** No bank is connected, and amounts, dates and accounts always come from a simulator.

The demo can replay transaction text that the categoriser never saw in training. **About 80% of that text comes from Lumen's own simulator; only the rest comes from held-out public datasets.** Measured on 2026-12-13 over 20 replays of 60 days: 81.3% simulator (78–86% per replay), 18.7% public.

## Known limitations

**On merchants the model never saw, it cannot tell its good guesses from its bad ones very well.** About 27% of the predictions it applied by itself in the demo were wrong, hardly better than the 31% in the review band. Only the suggestion-only band stands apart, and it is almost always wrong. The offline figure of about 0.99 for automatic predictions applies to merchants seen in training. This is why the review queue and corrections exist ([numbers](#why-the-app-is-less-accurate-than-the-offline-test)).

- **New merchants:** macro-F1 is about 0.60 on 50 simulated merchants the model never saw (95% CI 0.44–0.66) ([report](ml/reports/categorizer_v3_eval.md)).
- **Synthetic evidence only** for [forecasts](ml/reports/forecaster_comparison.md), [anomaly detection](ml/reports/anomaly_comparison.md) and [recurring payments](ml/reports/recurring_evaluation.md). Anomaly detection finds 57% of the simulated events and none of the 41 odd-hour payments.
- **The forecaster does not clearly beat simpler models.** MASE is 0.66 against 0.69 for a 28-day average, and SARIMA is slightly ahead with 0.65. LightGBM was kept because 79.5% of days fall inside its 80% range; SARIMA's range is too wide (94.6%).
- **No retrained model has been promoted.** The gate rejected both retrains in the app's version history.
- **Model health covers only the categoriser in depth.** The other models have a card with stored test results, but no drift or live accuracy. "Drifting" means that the data is different, not that the model got worse.
- **Not built in the web app:** a CSV import wizard (the API can import CSV files), data export, and screens to edit or delete transactions, budgets and goals.
- **Model file and evaluation JSONs are not in Git.** Build them with `docker compose run --rm trainer python -m ml.registry.setup`; this has not been proven on a fresh clone yet.
- **Single-tenant demo:** everyone who enters it shares one account. No bank is connected, and there is no hosted version.
- **Not in CI:** the Playwright tests, the ML tests that need trained models, and linting of `ml/`.

## What it does

Transactions come in by hand, from bank-statement CSVs, from a simulator, or in the demo from a replay. A calibrated model categorises each one. Predictions it is unsure about go to a **Review Stack**, and your corrections become per-user overrides and training data.

On top of the ledger, Lumen forecasts spending per category with prediction intervals, estimates the chance of going over each budget, detects recurring payments and raises insights such as duplicate charges, spikes and bursts of small payments.

| Phase | What it adds |
|---|---|
| **1 · Foundation** | Monorepo, Docker Compose stack, CI (lint, type checks, tests), pre-commit hooks |
| **2 · Data & auth** | PostgreSQL schema with Alembic migrations, Argon2 password hashing, short-lived JWT access tokens and rotating httpOnly refresh cookies |
| **3 · Finance core** | Wallets, double-row transfers linked by `transfer_group_id`, ledger-derived balances, budgets and savings goals, all in integer minor units |
| **4 · Ingestion** | A `TransactionSource` interface with `manual`, `csv` (generic, HDFC and SBI statement formats) and `simulator` sources |
| **5 · Categoriser** | TF-IDF (char + word n-grams) + calibrated `LinearSVC` with a deterministic merchant rules layer; transformer embeddings were evaluated and rejected ([ADR-0005](docs/adr/ADR-0005-categorizer-model-selection.md)) |
| **6 · ML integration** | Event-driven categorisation through Celery, confidence bands (auto-apply / review / unsure), active-learning feedback and per-user overrides |
| **7 · Forecasting** | LightGBM quantile forecaster (P10/P50/P90) with Indian calendar features, conformal calibration, and Monte Carlo budget-exceedance risk |
| **8 · Insights** | Robust z-score, duplicate-charge and velocity-burst detectors (an Isolation Forest was evaluated and is switched off); recurring-payment detection with graded confidence; alert gating and a daily cap |
| **9 · Web app** | Dashboard, transactions, analytics (Sankey "money river", heat calendar), wallets, goals, budgets, insights, recurring and the Review Stack, in light and dark themes |
| **9b · Direction & imports** | Direction-aware categorisation (a credit is never labelled as an expense), async batch imports with progress and crash-safe resume ([ADR-0013](docs/adr/ADR-0013-phase-9b-direction-imports-auth-personas.md)) |
| **9c · Demo & model lifecycle** | Single-tenant demo account; held-out replay with hidden labels and online accuracy; MLflow tracking and registry (`candidate` / `production` aliases); a trainer service that gates retrains; the API loads a hash-checked manifest and reports the served version ([workflow](docs/DEMO_WORKFLOW.md)) |
| **9d · Precomputed forecasts** | Forecasts are fitted in the worker after imports and transaction changes (debounced per user), stored with an input hash and model version, and only read by the API; the dashboard labels a forecast that is still computing or updating |
| **9e · Seed safety & feedback gate** | Demo seed and reset only touch a flagged account, after a confirmation and a verified backup; retrains are gated on held-out corrections (exact test) as well as global validation ([ADR-0016](docs/adr/ADR-0016-demo-seed-safety-and-feedback-gate.md)) |
| **9f · Wallets** | Add, edit, archive and transfer with a live preview; overdrawn, near-limit and over-limit states; balance history; a simulated household that tops up its wallets and pays its card ([ADR-0017](docs/adr/ADR-0017-wallet-semantics-and-household-transfers.md)) |
| **9g · Hardening** | Separate rate limits for sign-in and session refresh, one refresh shared across tabs, wallet locks that stop concurrent overdrafts, automatic migrations, and CI for the ML tests and secrets ([ADR-0018](docs/adr/ADR-0018-hardening-sessions-and-wallet-locks.md)) |
| **9h · Model health** | A read-only page for the demo account: live versions, retrain decisions, drift from the training data, calibration, per-category scores and accuracy on replayed rows ([ADR-0019](docs/adr/ADR-0019-model-health-monitoring.md)) |
| **9i · Evidence** | An append-only audit log, a retrain gate that always decides the same corrections the same way, a drift reference built from comparable data, and one command that builds the model on a fresh clone ([ADR-0020](docs/adr/ADR-0020-audit-log-stable-gate-and-fresh-clone.md)) |

## Screenshots

All from the demo account, 2026-12-14.

| Transactions | Analytics |
|---|---|
| ![Transactions](docs/screenshots/readme/transactions.png) | ![Analytics](docs/screenshots/readme/analytics.png) |

| Budgets | Insights |
|---|---|
| ![Budgets](docs/screenshots/readme/budgets.png) | ![Insights](docs/screenshots/readme/insights.png) |

| Model health |
|---|
| ![Model health: live versions, retrain decisions, drift, confidence and accuracy on replayed rows](docs/screenshots/readme/model-health.png) |

Older dark-theme and mobile versions are in [docs/screenshots/](docs/screenshots/).

## Architecture

```text
                    ┌──────────────────────────────┐
                    │  apps/web  (React + Vite)    │
                    │  typed client from OpenAPI   │
                    └──────────────┬───────────────┘
                                   │ HTTPS / JSON
┌──────────────────────────────────▼─────────────────────────────────────┐
│ apps/api  (FastAPI)                                                    │
│                                                                        │
│   api/ ──────▶ services/ ──────▶ domain/                               │
│   thin routers  use cases,        pure Python entities and rules       │
│   & schemas     auth scoping,     (no framework imports)               │
│                 transactions                                           │
│                    │                                                   │
│                    ├──────▶ repositories/  ──▶ PostgreSQL              │
│                    │        Protocols + SQLAlchemy 2.0 async            │
│                    │                                                   │
│                    └──────▶ ML interfaces  ──▶ versioned artifacts     │
│                             Categorizer · Forecaster · AnomalyDetector │
│                                                                        │
│   workers/ (Celery) ◀── Redis ──▶ forecast cache · rate limits         │
└────────────────────────────────────────────────────────────────────────┘
                                   ▲
                                   │ loads artifacts (never trains)
                    ┌──────────────┴───────────────┐
                    │  ml/  offline training,      │
                    │  seeded & reproducible eval  │
                    └──────────────────────────────┘
```

**Rules the codebase holds to:**

- **Strict layering.** Routers never touch the database or ORM; `domain/` has zero framework imports. An architecture test enforces both.
- **Money is an integer.** Every amount that is stored, sent or shown is paise in an `int` named `*_minor`. Forecasting calculates in floating point and rounds its results to whole paise.
- **Ledger-derived balances.** A wallet's balance is computed from its ledger, never stored as a mutable column.
- **Multi-tenant isolation.** Every query is scoped by `user_id`, and every user-data feature has tests proving user A can't read or change user B's data.
- **Swappable models.** The API depends only on model interfaces; training happens offline in `ml/`.

## Tech stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async, asyncpg), Alembic, Celery, Redis, Argon2 |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, TanStack Query, React Router, Recharts, d3-sankey, Motion, Zod, openapi-fetch |
| ML | scikit-learn, LightGBM, pandas, PyArrow; MLflow for experiment tracking and the model registry (trainer service only; the API never calls MLflow) |
| Testing | pytest, Hypothesis, Vitest, MSW, Playwright |
| Quality | ruff, black, mypy (strict on domain and services), ESLint, Prettier, `tsc --noEmit`, pre-commit, GitHub Actions |
| Infra | Docker, Docker Compose |

## Project structure

```text
Lumen/
├── apps/
│   ├── api/                    # FastAPI backend
│   │   ├── alembic/            # database migrations
│   │   ├── src/lumen_api/
│   │   │   ├── api/            # routers and request/response schemas
│   │   │   ├── services/       # use cases
│   │   │   ├── domain/         # entities and business rules
│   │   │   ├── repositories/   # persistence interfaces + SQLAlchemy implementations
│   │   │   ├── ingestion/      # manual / CSV / simulator / replay transaction sources
│   │   │   ├── workers/        # Celery tasks
│   │   │   └── core/           # settings, database, migrations
│   │   └── tests/
│   └── web/                    # React frontend
│       ├── src/
│       └── e2e/                # Playwright tests
├── ml/
│   ├── data/                   # dataset building, simulator, frozen test sets
│   ├── features/
│   ├── models/                 # categorizer, forecaster, anomaly, recurring
│   ├── config/                 # versioned thresholds
│   ├── model_cards/
│   ├── reports/                # evaluation reports
│   └── tests/
├── infra/                      # notes only; the stack is docker-compose.yml
├── docs/
│   ├── adr/                    # Architecture Decision Records
│   └── screenshots/
├── docker-compose.yml
└── Makefile
```

## Configuration and operation

### Environment

`.env.example` has development defaults. Before deploying anywhere, set real database credentials and `APP_ENV=production`. `.env` is gitignored and must never be committed.

The API and the worker refuse to start if `JWT_SECRET_KEY` is the public default, empty or shorter than 32 characters, unless `APP_ENV` is explicitly `development` or `test` (unset counts as production). Compose reads the key, `ADMIN_TOKEN` and the `DEMO_USER_*` credentials from `.env` and has no fallback value for them.

After changing the key, run `docker compose up -d api worker` so that both read it. Every access token becomes invalid at once. A browser tab gets a new one by itself through its refresh cookie; scripts and API clients must sign in again. To force every browser to sign in again too, also delete the rows of the `refresh_tokens` table.

### Database migrations

`docker compose up` runs a `migrate` service once, before the API and the worker start. It applies pending migrations, logs the revision before and after (`docker compose logs migrate`), and exits. If it fails, the API and the worker do not start.

It only upgrades. A migration that would drop a table or column, delete rows or change a column's type is refused, and the database stays as it was. Apply such a migration yourself, after a backup:

```bash
make migrate
```

**To switch it off**, set `AUTO_MIGRATE=false` in `.env`. The service then only logs which migrations are pending, and you apply them with `make migrate`.

### Web app in Docker

To run the web app in Docker instead of with `npm run dev`, use the `web` profile. Both use port 5173, so run only one.

```bash
docker compose --profile web up --build -d
```

**Simulate** (in Settings and the command palette) appears only in development builds, which both of these are.

### Demo mode (single tenant)

Set `DEMO_MODE_ENABLED=true`, `DEMO_USER_EMAIL` and `DEMO_USER_PASSWORD` in `.env` (and leave `REGISTRATION_ENABLED` empty or `false`: registration is closed by default in production). Then seed the account and sign in with **Enter demo**:

```bash
docker compose exec api python -m lumen_api.cli seed-demo
```

`seed-demo` and `reset-demo` only touch an account flagged as the demo account, and refuse any other account that has that email. Before deleting anything they show the row counts, ask for confirmation (`--yes` in scripts) and write a database backup to `backups/` ([ADR-0016](docs/adr/ADR-0016-demo-seed-safety-and-feedback-gate.md)).

Settings → *Replay held-out data* imports N days at once or runs a paced live feed. Amounts, dates, accounts and direction come from the simulator. The text comes from two evaluation splits: `final_test` (public datasets and simulator output) and `merchant_heldout` (simulator output only). A row is used only if its text and merchant appear in no training or validation file. The rows' true categories are stored in a separate evaluation table and only ever come back as online accuracy. `ml.registry.setup` builds this pool.

### Model health

Signed in to the demo account, open **Model health** in the sidebar. It shows which models are in use, every retrain decision, whether recent transactions still look like the training data, and how often the categoriser was right on replayed rows. Accuracy needs a replay first. The page opens for the demo account only; the same endpoints under `/api/v1/admin/models` also accept `X-Admin-Token`.

**The demo is expected to say "Drifting".** Every replayed merchant is new to the model, so its categories and confidence differ from training. Amounts are within the normal range. The alert means that the data is different, not that the model got worse ([ADR-0020](docs/adr/ADR-0020-audit-log-stable-gate-and-fresh-clone.md)).

The page also shows the **audit log**: sign-in failures, corrections, retrain decisions, rollbacks, demo resets and wallet changes, each with a request ID. Entries cannot be changed or deleted.

The `beat` service asks the worker to check for drift every 15 minutes (`MODEL_MONITOR_INTERVAL_SECONDS`); imports also trigger a check. Run only one `beat`. If you registered a model before this page existed, write its stored predictions once:

```bash
docker compose run --rm trainer python -m ml.registry.lifecycle export-evaluations
```

### ML artifacts

Trained models (`*.joblib`, `*.pkl`) and experiment stores are **not** kept in the repository. `ml.registry.setup` builds them ([How to run](#how-to-run), step 3) and writes `ml/artifacts/categorizer/production.manifest.json`. The API loads the model from there after checking its SHA-256; `GET /health` shows the served version. Without a manifest, the API loads `ML_MODEL_ARTIFACT_PATH`, and without a model it uses the merchant rules.

## How to reproduce results

The evaluation scripts run outside Docker, with Python 3.11, from the repository root:

```bash
python -m venv ml/.venv                  # on Windows use ml/.venv/Scripts/ instead of ml/.venv/bin/
ml/.venv/bin/pip install "./ml[train,evaluate,embeddings,download,dev]"
for d in mitulshah expense_tracker arunagirinathan; do ml/.venv/bin/python -m ml.data.download --dataset $d; done
make data
make train-categorizer                   # about 6 minutes; skip it if step 3 above has built the model
```

| Result | Command (`python` = `ml/.venv/bin/python`) | Report |
|---|---|---|
| Categoriser | `python -m ml.models.categorizer.eval_v3` | [categorizer_v3_eval.md](ml/reports/categorizer_v3_eval.md) |
| Forecaster | `python -m ml.models.forecaster.evaluate` | [forecaster_comparison.md](ml/reports/forecaster_comparison.md) |
| Anomaly detection (about 17 minutes) | `python -m ml.models.anomaly.evaluate` | [anomaly_comparison.md](ml/reports/anomaly_comparison.md) |
| Recurring payments | `python -m ml.models.recurring.evaluate` | [recurring_evaluation.md](ml/reports/recurring_evaluation.md) |
| Accuracy in the running app | Replay 60 days, then open **Model health** | [PHASE_STATUS.md](docs/PHASE_STATUS.md), phase 9h |

- The scripts write to `ml/artifacts/_scratch/`. They change committed configs and reports only with `--promote`.
- Every run is logged to the local MLflow store (`ml/mlflow/`, ignored by Git) with its parameters, metrics, input-file hashes and Git commit.
- `embeddings` installs PyTorch. It is only used to compare the served model with an embedding model.
- Training is seeded, but a rebuild is not byte-identical. One on 2026-12-13 scored macro-F1 0.9900 on the held-out test and 0.6003 on unseen simulated merchants; the shipped model scores 0.9900 and 0.5990.

What each result proves is explained in [docs/ML_EVIDENCE.md](docs/ML_EVIDENCE.md). The figures that may be quoted are in [docs/RESUME_NUMBERS.md](docs/RESUME_NUMBERS.md).

### Why the app is less accurate than the offline test

Model health showed this after several replays (2026-12-14). **The figures change with the number of replays.**

| Band | Replayed rows | Right in the app | Offline, mostly merchants seen in training | Offline, 50 unseen merchants |
|---|---|---|---|---|
| Applied automatically | 343 | 73% | 99.7% | 85.0% |
| Sent to review | 156 | 69% | 77.5% | 43.0% |
| Suggestion only | 179 | 1% | 42.3% | 8.3% |
| All | 678 | 53% | 98.7% | 58.4% |

Every replayed merchant is new to the model, so the last column is the fair comparison. The replay also repeats a few merchants, so one misread merchant moves the figures a lot. A rule sends unfamiliar merchants to review, but it misses misspellings such as "LICIOUS FRESH", where exactly half of the words are known ([details](docs/ML_EVIDENCE.md#7-online-against-offline-accuracy)).

## Running tests

```bash
make test        # API tests; web type check, tests and build
make lint        # ruff, black --check, mypy, eslint, prettier --check
```

Frontend only:

```bash
cd apps/web
npm test         # Vitest + MSW
npm run e2e      # Playwright (needs the stack running)
```

`e2e/model-health.spec.ts` runs the whole model lifecycle: reset, replay, correct, retrain, and the decision on the page. **It wipes the demo account and may promote a new model**, so it is skipped unless `E2E_ADMIN_TOKEN` is set. Use it on a throwaway stack.

Some tests need more than a checkout, so pytest markers set them apart:

| Suite | Marker | Needs | In CI |
|---|---|---|---|
| API | none | nothing: SQLite in memory | yes |
| API | `postgres` | PostgreSQL, because SQLite has no row locks; skipped without `TEST_DATABASE_URL` | yes |
| ML | none | `pip install "./ml[train,evaluate,dev]"` | yes |
| ML | `slow` | the same; real MLflow stores and a 50,000-row dataset | no |
| ML | `artifacts` | the trained models above | no |

```bash
python -m pytest ml/tests -m "not artifacts and not slow"     # what CI runs
python -m pytest ml/tests                                     # everything

cd apps/api                                                   # the database is wiped, so its name must end in _test
TEST_DATABASE_URL=postgresql+asyncpg://user:password@localhost:5432/lumen_test pytest -m postgres
```

CI runs on every push to `main` and on pull requests into it: API lint, types and tests (SQLite, then PostgreSQL), the fast ML tests, web lint, types, tests and production build, and a gitleaks scan of the whole Git history.

## Architecture Decision Records

| ADR | Decision |
|---|---|
| [0001](docs/adr/ADR-0001-monorepo-and-architecture.md) | Monorepo and layered architecture |
| [0002](docs/adr/ADR-0002-database-and-auth.md) | Database schema, category seed and authentication |
| [0003](docs/adr/ADR-0003-core-finance-domain.md) | Core finance domain: ledger, wallets, transfers |
| [0004](docs/adr/ADR-0004-transaction-ingestion-and-simulator.md) | Transaction ingestion and simulator |
| [0005](docs/adr/ADR-0005-ml-data-layer.md) | ML data layer |
| [0005](docs/adr/ADR-0005-categorizer-model-selection.md) | Categoriser model selection |
| [0006](docs/adr/ADR-0006-ml-integration-and-active-learning.md) | ML integration and active learning |
| [0007](docs/adr/ADR-0007-spending-forecaster-and-budget-risk.md) | Spending forecaster and Monte Carlo budget risk |
| [0008](docs/adr/ADR-0008-anomaly-and-recurring-detection.md) | Anomaly and recurring-payment detection |
| [0009](docs/adr/ADR-0009-alert-gating-and-graded-recurring-confidence.md) | Alert gating and graded recurring confidence |
| [0010](docs/adr/ADR-0010-pipeline-ordering-event-day-cap-and-eval-safety.md) | Pipeline ordering, event-day cap and evaluation safety |
| [0011](docs/adr/ADR-0011-frontend-data-contract-additions.md) | Frontend data contract additions |
| [0012](docs/adr/ADR-0012-frontend-architecture.md) | Frontend architecture |
| [0013](docs/adr/ADR-0013-phase-9b-direction-imports-auth-personas.md) | Direction-aware categorisation and async imports |
| [0014](docs/adr/ADR-0014-single-tenant-demo-replay-and-model-lifecycle.md) | Single-tenant demo, held-out replay, K-count retraining, MLflow lifecycle |
| [0015](docs/adr/ADR-0015-precomputed-forecasts.md) | Precomputed forecasts: no model fitting in requests |
| [0016](docs/adr/ADR-0016-demo-seed-safety-and-feedback-gate.md) | Demo seed safety; a retrain gate that sees held-out feedback |
| [0017](docs/adr/ADR-0017-wallet-semantics-and-household-transfers.md) | Wallet semantics, overdrafts and net worth; transfers in the simulator |
| [0018](docs/adr/ADR-0018-hardening-sessions-and-wallet-locks.md) | Auth limits, session refresh, wallet locks, automatic migrations, CI |
| [0019](docs/adr/ADR-0019-model-health-monitoring.md) | Model health: exported evaluations, drift, replay accuracy and who may see them |
| [0020](docs/adr/ADR-0020-audit-log-stable-gate-and-fresh-clone.md) | Append-only audit log, a stable retrain gate, a comparable drift reference, and the fresh-clone setup command |

Verification notes from Phase 8 on are in [docs/PHASE_STATUS.md](docs/PHASE_STATUS.md). The demo's replay → review → retrain → gate loop, with a measured run, is in [docs/DEMO_WORKFLOW.md](docs/DEMO_WORKFLOW.md), and the recording script with its results in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Roadmap

- [ ] Fuel-aware baseline for amount-spike alerts (fuel is currently the main source of false positives)
- [ ] Validate anomaly and recurring detection on real, consented transaction data (they are validated on synthetic data so far)
- [ ] Improve `odd_hour` anomaly recall
- [ ] Hosted demo deployment
- [ ] Data export (account deletion and password change exist since Phase 9c)
- [ ] Decide the retrain gate's global allowance (one bootstrap standard error rejected a candidate over 2 of 12,026 rows; see ADR-0016)
- [ ] Shared and family wallets

## License

**All Rights Reserved.** This code is publicly viewable for portfolio and evaluation purposes only. No permission is granted to use, copy, modify, distribute or present any part of it as your own without prior written permission. See [LICENSE](LICENSE).

## Author

**Gandharva** · [github.com/G-JARVIS](https://github.com/G-JARVIS)
