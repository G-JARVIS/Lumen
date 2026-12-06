# Lumen

AI-powered personal finance manager built with production-grade full-stack and ML engineering practices.

## Architecture

Lumen is structured as a monorepo separating the web client, backend API, offline ML pipelines, and infrastructure:

```text
Lumen/
├── apps/
│   ├── api/          # FastAPI (Python 3.11), Pydantic v2, SQLAlchemy 2.0 async, Alembic
│   └── web/          # React, TypeScript, Vite, Tailwind CSS, shadcn/ui
├── ml/               # Offline model training, evaluation, versioned artifacts
├── infra/            # Infrastructure & deployment configs
└── docs/
    └── adr/          # Architecture Decision Records
```

### Backend Layering (`apps/api`)

```text
api (thin routers) ──▶ services (use cases) ──▶ domain (pure Python entities/rules)
                                │
                                ▼
                     repositories (DB access behind interfaces)
```

### Core Engineering Invariants

- **Money**: Stored strictly as integer minor units (paise) with `*_minor` naming; never `float`.
- **Ledger & Transfers**: Wallet balances are derived from the ledger; transfers are two linked rows sharing `transfer_group_id`.
- **Multi-Tenant Isolation**: Every query is scoped by `user_id` and verified with cross-user isolation tests.
- **ML Contracts**: `Categorizer`, `Forecaster`, and `AnomalyDetector` interfaces decouple inference from offline, seeded, versioned training in `ml/`.
- **Transaction Sources**: Ingestion uses a `TransactionSource` interface (`manual`, `csv`, `simulator`).

## Quick Start

1. Copy `.env.example` to `.env` (optional; compose includes local defaults):
   ```bash
   cp .env.example .env
   ```
2. Start the stack:
   ```bash
   docker compose up --build -d
   ```
3. Verify the API health endpoint:
   ```bash
   curl http://localhost:8000/health
   ```
4. Open the web app at `http://localhost:5173`.

## Common Commands (`Makefile`)

- `make up` — Build and start Postgres, Redis, API, and Web containers
- `make down` — Stop all containers
- `make test` — Run backend `pytest` suite and frontend typecheck/build
- `make lint` — Run `ruff`, `black --check`, `mypy`, `eslint`, and `prettier --check`
- `make migrate` — Apply Alembic database migrations

