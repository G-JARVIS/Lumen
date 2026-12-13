# Lumen

**Lumen is a personal finance manager for Indian users. It categorises spending, forecasts the month ahead and flags unusual charges, on top of an exact integer ledger.** It is a portfolio project: a React app, a layered FastAPI backend and an offline machine-learning workspace.

| Dashboard | Wallets |
|---|---|
| ![Dashboard: net worth, spending forecast, budgets, recent activity and review suggestions](docs/screenshots/readme/dashboard.png) | ![Wallets: bank account, UPI, credit card and cash, with balances and trends](docs/screenshots/wallets/after/wallets-dark-1440.png) |

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/license-All%20Rights%20Reserved-red)

## Run it

You need Docker with Docker Compose, and about 3.5 GB of disk for the images.

1. Create `.env`, then generate a signing key and put it in `.env` as `JWT_SECRET_KEY`, in place of the placeholder:

   ```bash
   cp .env.example .env
   python -c "import secrets; print(secrets.token_urlsafe(48))"    # or: openssl rand -base64 48
   ```

2. Start everything:

   ```bash
   docker compose --profile web up --build -d
   ```

Open `http://localhost:5173`, create an account and a wallet, then choose **Settings → Simulate 90 days** to fill it with transactions. API docs are at `http://localhost:8000/docs` and the MLflow UI at `http://localhost:5000`. The first start builds the images and takes several minutes.

A fresh clone has no trained models, so categorisation uses a small set of merchant rules until you [build one](#ml-artifacts).

## The data

**All data is simulated, or replayed from held-out public datasets. There is no real bank data.** No bank is connected, and amounts, dates and accounts always come from a simulator.

The demo can replay transaction text that the categoriser never saw in training. **About 80% of that text comes from Lumen's own simulator; only the rest comes from held-out public datasets.** Measured on 2026-12-13 over 20 replays of 60 days: 81.3% simulator (78–86% per replay), 18.7% public.

## Known limitations

Every figure here was re-measured on 2026-12-13, except where it says otherwise.

- **New merchants are hard for the categoriser.** On 50 **simulated merchants** it had never seen, macro-F1 is **0.60** (95% CI 0.44–0.66), and 85% of the categories it applied by itself were right. On the main sealed test set macro-F1 is 0.99, but 47% of those rows are simulated too ([report](ml/reports/categorizer_v3_eval.md)).
- **Anomaly detection is validated on synthetic data only.** On 90 simulated users it finds 57% of the injected events (95% CI 49–64%) with 0.40 false alarms per user per month. It finds 0% of odd-hour payments, 29% of large payments to new merchants and 50% of duplicate charges ([report](ml/reports/anomaly_comparison.md)).
- **Forecasts are validated on synthetic data only.** On three simulated households: sMAPE 62%, MASE 0.66, and 79.5% of days inside the 80% range. A SARIMA model scored slightly better on the point forecast (62%, 0.65), but its range was too wide ([report](ml/reports/forecaster_comparison.md)).
- **Recurring payments are validated on synthetic data only.** Precision and recall are 100% on 30 simulated users, which mostly shows that the simulated subscriptions are easy ([report](ml/reports/recurring_evaluation.md)).
- **The demo is single-tenant.** Everyone who enters it shares one account, and registration is closed in production by default. The schema and the API are multi-user.
- **Not deployed.** There is no hosted version.
- **Not in CI:** the Playwright tests, the ML tests that need trained models, and linting of `ml/`.
- A wallet's opening balance cannot be edited after it is created.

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

| Transactions | Analytics |
|---|---|
| ![Transactions](docs/screenshots/readme/transactions.png) | ![Analytics](docs/screenshots/readme/analytics.png) |

| Budgets | Insights |
|---|---|
| ![Budgets](docs/screenshots/readme/budgets.png) | ![Insights](docs/screenshots/readme/insights.png) |

Light-theme and mobile (390 px) versions of every page are in [docs/screenshots/phase9/](docs/screenshots/phase9/). They were taken before the wallets redesign; the current wallets pages are in [docs/screenshots/wallets/](docs/screenshots/wallets/), and the Model health page is in [docs/screenshots/model-health/](docs/screenshots/model-health/).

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

### Frontend on the host

For frontend development, start the stack without the `web` profile and run Vite yourself (Node.js 22). Both use port 5173, so run only one.

```bash
docker compose up --build -d
cd apps/web
npm install
npm run dev
```

**Simulate** (in Settings and the command palette) appears only in development builds, which both of these are.

### Demo mode (single tenant)

Set `DEMO_MODE_ENABLED=true`, `DEMO_USER_EMAIL` and `DEMO_USER_PASSWORD` in `.env` (and leave `REGISTRATION_ENABLED` empty or `false`: registration is closed by default in production). Then seed the account and sign in with **Enter demo**:

```bash
docker compose exec api python -m lumen_api.cli seed-demo
```

`seed-demo` and `reset-demo` only touch an account flagged as the demo account, and refuse any other account that has that email. Before deleting anything they show the row counts, ask for confirmation (`--yes` in scripts) and write a database backup to `backups/` ([ADR-0016](docs/adr/ADR-0016-demo-seed-safety-and-feedback-gate.md)).

Settings → *Replay held-out data* imports N days at once or runs a paced live feed. Amounts, dates, accounts and direction come from the simulator. The text comes from two evaluation splits: `final_test` (public datasets and simulator output) and `merchant_heldout` (simulator output only). A row is used only if its text and merchant appear in no training or validation file. The rows' true categories are stored in a separate evaluation table and only ever come back as online accuracy. Build the pool once with `python -m ml.data.replay build` (needs the processed datasets).

### Model health

Signed in to the demo account, open **Model health** in the sidebar. It shows which models are in use, every retrain decision, whether recent transactions still look like the training data, and how often the categoriser was right on replayed rows. Accuracy needs a replay first. The page opens for the demo account only; the same endpoints under `/api/v1/admin/models` also accept `X-Admin-Token`.

**The demo is expected to say "Drifting".** The replay uses merchants and amounts that the model never saw in training.

The `beat` service asks the worker to check for drift every 15 minutes (`MODEL_MONITOR_INTERVAL_SECONDS`); imports also trigger a check. Run only one `beat`. If you registered a model before this page existed, write its stored predictions once:

```bash
docker compose run --rm trainer python -m ml.registry.lifecycle export-evaluations
```

### ML artifacts

Trained models (`*.joblib`, `*.pkl`) and experiment stores are **not** kept in the repository. Without them the API still runs: categorisation falls back to the rules layer. To build the categoriser that the API serves, from the repository root with Python 3.11:

```bash
python -m venv ml/.venv                  # on Windows use ml/.venv/Scripts/ instead of ml/.venv/bin/
ml/.venv/bin/pip install "./ml[train,evaluate,embeddings,download,dev]"
for d in mitulshah expense_tracker arunagirinathan; do ml/.venv/bin/python -m ml.data.download --dataset $d; done
make data
make train-categorizer
```

- The downloads come from Hugging Face. It can ask you to accept a dataset's terms and sign in; the script says so when it happens.
- `embeddings` installs PyTorch. Training uses it only to compare the served model with an embedding model.
- `make train-categorizer` runs `finalize_v3`, which took about 6 minutes on the development machine. It writes to `ml/artifacts/_scratch/` and installs the model only if `ml/artifacts/categorizer/model_a_v3.joblib` does not exist yet.
- Training is seeded, but a rebuild is not byte-identical. One on 2026-12-13 scored macro-F1 0.9900 on the sealed test and 0.6003 on unseen simulated merchants; the shipped model scores 0.9900 and 0.5990.

Evaluation scripts also write to `ml/artifacts/_scratch/` and update committed configs and reports only with `--promote`. Every run is logged to the local MLflow store (`ml/mlflow/`, gitignored) with its params, metrics, input-file hashes and git commit.

To serve the model through the registry, register it once: `docker compose run --rm trainer python -m ml.registry.lifecycle bootstrap`. This writes `ml/artifacts/categorizer/production.manifest.json`, which the API loads after checking the artifact's SHA-256 (`GET /health` shows the served version). Without a manifest, the API loads `ML_MODEL_ARTIFACT_PATH`.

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

Verification notes from Phase 8 on are in [docs/PHASE_STATUS.md](docs/PHASE_STATUS.md). The demo's replay → review → retrain → gate loop, with a measured run, is in [docs/DEMO_WORKFLOW.md](docs/DEMO_WORKFLOW.md).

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
