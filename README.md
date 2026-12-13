# Lumen

**A personal finance manager that categorises your spending, forecasts the month ahead and flags what looks wrong, built on an exact integer ledger.**

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/license-All%20Rights%20Reserved-red)

---

## Overview

Lumen tracks money across wallets for Indian users (amounts in ₹, stored as paise). Transactions come in by hand, from bank-statement CSVs, from a built-in simulator, or (in the single-tenant demo) replayed from held-out public dataset rows. Each transaction is categorised by a calibrated ML model that knows when it isn't sure: low-confidence predictions go to a **Review Stack**, and your corrections feed back into the model.

On top of the ledger, Lumen forecasts spending per category with prediction intervals, estimates the chance of going over each budget, detects recurring payments and raises anomaly insights such as duplicate charges, sudden spikes and bursts of small spends.

The project is a monorepo with a layered FastAPI backend, a React frontend and an offline, reproducible ML workspace. Every significant decision is recorded as an [Architecture Decision Record](docs/adr/).

## Key features

| Phase | What it adds |
|---|---|
| **1 · Foundation** | Monorepo, Docker Compose stack, CI (lint, type checks, tests), pre-commit hooks |
| **2 · Data & auth** | PostgreSQL schema with Alembic migrations, Argon2 password hashing, short-lived JWT access tokens and rotating httpOnly refresh cookies |
| **3 · Finance core** | Wallets, double-row transfers linked by `transfer_group_id`, ledger-derived balances, budgets and savings goals, all in integer minor units |
| **4 · Ingestion** | A `TransactionSource` interface with `manual`, `csv` (generic, HDFC and SBI statement formats) and `simulator` sources |
| **5 · Categoriser** | TF-IDF (char + word n-grams) + calibrated `LinearSVC` with a deterministic merchant rules layer; transformer embeddings were evaluated and rejected ([ADR-0005](docs/adr/ADR-0005-categorizer-model-selection.md)) |
| **6 · ML integration** | Event-driven categorisation through Celery, confidence bands (auto-apply / review / unsure), active-learning feedback and per-user overrides |
| **7 · Forecasting** | LightGBM quantile forecaster (P10/P50/P90) with Indian calendar features, conformal calibration, and Monte Carlo budget-exceedance risk |
| **8 · Insights** | Robust z-score, Isolation Forest, duplicate-charge and velocity-burst detectors; recurring-payment detection with graded confidence; alert gating and a daily cap |
| **9 · Web app** | Dashboard, transactions, analytics (Sankey "money river", heat calendar), wallets, goals, budgets, insights, recurring and the Review Stack, in light and dark themes |
| **9b · Hardening** | Direction-aware categorisation (credits can't become expenses), async batch imports with progress and crash-safe resume, auth rate limits, demo personas |
| **9c · Demo & model lifecycle** | Single-tenant demo account with closed registration; held-out dataset replay with hidden labels and online accuracy; MLflow tracking and registry (`candidate` / `production` aliases); a trainer service that gates retrains; the API loads a hash-checked manifest and reports the served version ([workflow](docs/DEMO_WORKFLOW.md)) |
| **9d · Precomputed forecasts** | Forecasts are fitted in the worker after imports and transaction changes (debounced per user), stored with an input hash and model version, and only read by the API; the dashboard labels a forecast that is still computing or updating |
| **9e · Seed safety & feedback gate** | Demo seed and reset only touch a flagged account, after a confirmation and a verified backup; retrains are gated on held-out corrections (exact test) as well as global validation ([ADR-0016](docs/adr/ADR-0016-demo-seed-safety-and-feedback-gate.md)) |
| **9f · Wallets** | Add, edit, archive and transfer with a live preview; overdrawn, near-limit and over-limit states; balance history; a simulated household that tops up its wallets and pays its card ([ADR-0017](docs/adr/ADR-0017-wallet-semantics-and-household-transfers.md)) |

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

- **Strict layering.** Routers never touch the database or ORM; `domain/` has zero framework imports. This is enforced by an architecture test.
- **Money is an integer.** Every amount is paise in an `int` named `*_minor`. There is no `float` money anywhere, frontend included.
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
│   │   │   ├── ingestion/      # manual / CSV / simulator transaction sources
│   │   │   ├── workers/        # Celery tasks
│   │   │   └── core/           # settings, database, security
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
├── infra/
├── docs/
│   ├── adr/                    # Architecture Decision Records
│   └── screenshots/
├── docker-compose.yml
└── Makefile
```

## Getting started

### Prerequisites

- Docker and Docker Compose
- Node.js 22 (to run the frontend on the host)
- Python 3.11 (only for local ML training or running tests outside Docker)

### 1. Configure the environment

```bash
cp .env.example .env
```

`.env.example` has development defaults. Before deploying anywhere, set real database credentials and `APP_ENV=production`. `.env` is gitignored and must never be committed.

**JWT signing key.** Generate one and put it in `.env` as `JWT_SECRET_KEY`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"    # or: openssl rand -base64 48
docker compose up -d api worker                                  # recreate, so they read the new key
```

The API and the worker refuse to start if the key is the public default, empty or shorter than 32 characters, unless `APP_ENV` is explicitly `development` or `test` (unset counts as production). Compose reads the key, `ADMIN_TOKEN` and the `DEMO_USER_*` credentials from `.env` and has no fallback value for them.

Changing the key invalidates every access token at once, so existing development sessions have to authenticate again. A browser tab does this by itself through its refresh cookie; scripts and API clients that hold a token must sign in again. To force every browser to sign in again too, also delete the rows of the `refresh_tokens` table.

### 2. Start the backend

```bash
docker compose up --build -d     # Postgres, Redis, API, worker, trainer and the MLflow UI (:5000)
make migrate                     # apply database migrations
curl http://localhost:8000/health
```

Interactive API docs are at `http://localhost:8000/docs`.

### 3. Start the frontend

On the host (recommended for development):

```bash
cd apps/web
npm install
npm run dev
```

Or in Docker, with no local Node needed:

```bash
docker compose --profile web up --build -d
```

Both serve `http://localhost:5173`; run only one. Register an account, then use the development-only **Simulate** action on the dashboard to fill it with realistic transactions.

### Demo mode (single tenant)

Set `DEMO_MODE_ENABLED=true`, `DEMO_USER_EMAIL` and `DEMO_USER_PASSWORD` in `.env` (and leave `REGISTRATION_ENABLED` empty or `false`: registration is closed by default in production). Then seed the account and sign in with **Enter demo**:

```bash
docker compose exec api python -m lumen_api.cli seed-demo
```

`seed-demo` and `reset-demo` only touch an account flagged as the demo account, and refuse any other account that has that email. Before deleting anything they show the row counts, ask for confirmation (`--yes` in scripts) and write a database backup to `backups/` ([ADR-0016](docs/adr/ADR-0016-demo-seed-safety-and-feedback-gate.md)).

The demo's data is **simulated or replayed from held-out data, not real money**. Settings → *Replay held-out data* imports N days at once or runs a paced live feed. Amounts, dates, accounts and direction come from the simulator. The transaction text comes from the held-out evaluation splits (`final_test`, `merchant_heldout`), and only from rows whose text and merchant appear in no training or validation file. Build that pool once with `python -m ml.data.replay build` (needs the processed datasets). The rows' true categories are stored in a separate evaluation table and only ever come back as online accuracy.

### ML artifacts

Trained model binaries (`*.joblib`, `*.pkl`) and experiment stores are **not** kept in the repository. Without them the API still runs: categorisation falls back to the deterministic rules layer. To build the production categoriser locally:

1. Create a Python 3.11 virtual environment at `ml/.venv` and install `ml/` with its training dependencies (scikit-learn, LightGBM, MLflow). See [ml/README.md](ml/README.md).
2. Build the dataset and train:

   ```bash
   make data
   make train-categorizer
   ```

Training is seeded and reproducible. Evaluation scripts write to `ml/artifacts/_scratch/` and only update committed configs and reports when run with `--promote`. Every training and evaluation run is also logged to the local MLflow store (`ml/mlflow/`, gitignored) with its params, metrics, input-file hashes and git commit.

To serve the model through the registry, register it once: `docker compose run --rm trainer python -m ml.registry.lifecycle bootstrap`. This writes `ml/artifacts/categorizer/production.manifest.json`, which the API loads after checking the artifact's SHA-256 (`GET /health` shows the served version). Without a manifest, the API loads `ML_MODEL_ARTIFACT_PATH` as before.

## Running tests

```bash
make test        # backend pytest + frontend typecheck and build
make lint        # ruff, black --check, mypy, eslint, prettier --check
```

Frontend only:

```bash
cd apps/web
npm test         # Vitest + MSW
npm run e2e      # Playwright (needs the stack running)
```

ML (needs the trained artifacts above):

```bash
ml/.venv/bin/python -m pytest ml/tests -q
```

CI runs lint, type checks, tests and the production build on every push.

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
| [0013](docs/adr/ADR-0013-phase-9b-direction-imports-auth-personas.md) | Direction-aware categorisation, async imports, auth limits, demo personas |
| [0014](docs/adr/ADR-0014-single-tenant-demo-replay-and-model-lifecycle.md) | Single-tenant demo, held-out replay, K-count retraining, MLflow lifecycle |
| [0015](docs/adr/ADR-0015-precomputed-forecasts.md) | Precomputed forecasts: no model fitting in requests |
| [0016](docs/adr/ADR-0016-demo-seed-safety-and-feedback-gate.md) | Demo seed safety; a retrain gate that sees held-out feedback |
| [0017](docs/adr/ADR-0017-wallet-semantics-and-household-transfers.md) | Wallet semantics, overdrafts and net worth; transfers in the simulator |

Detailed verification notes for each phase are in [docs/PHASE_STATUS.md](docs/PHASE_STATUS.md). The demo's replay → review → retrain → gate loop, with a measured run, is in [docs/DEMO_WORKFLOW.md](docs/DEMO_WORKFLOW.md).

## Screenshots

| Dashboard | Transactions |
|---|---|
| ![Dashboard](docs/screenshots/phase9/dashboard-dark-1440.png) | ![Transactions](docs/screenshots/phase9/transactions-dark-1440.png) |

| Analytics | Budgets |
|---|---|
| ![Analytics](docs/screenshots/phase9/analytics-dark-1440.png) | ![Budgets](docs/screenshots/phase9/budgets-dark-1440.png) |

| Insights | Recurring |
|---|---|
| ![Insights](docs/screenshots/phase9/insights-dark-1440.png) | ![Recurring](docs/screenshots/phase9/recurring-dark-1440.png) |

Light-theme and mobile (390 px) versions of every page are in [docs/screenshots/phase9/](docs/screenshots/phase9/).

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
