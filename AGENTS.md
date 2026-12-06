# Lumen — Project Rules & Non-Negotiable Conventions

Lumen is an AI-powered personal finance manager built as a production-quality portfolio project. Every contributor and AI agent working in this repository MUST follow these rules without exception.

---

## 1. Monorepo Structure

- `apps/web/` — Frontend: React + TypeScript + Vite + Tailwind CSS + shadcn/ui
- `apps/api/` — Backend: FastAPI, Python 3.11, Pydantic v2, SQLAlchemy 2.0 (async), Alembic
- `ml/` — Machine learning: offline training, evaluation, reproducible experiments, versioned artifacts, and model interfaces
- `infra/` — Infrastructure configs, Docker/Compose support scripts, and deployment definitions
- `docs/` — Documentation and Architecture Decision Records (`docs/adr/`)

Do not introduce unapproved third-party libraries or frameworks without explicit discussion.

---

## 2. Backend Layering (`apps/api`)

Strict unidirectional dependency flow:

```text
api (thin routers) -> services (use cases) -> domain (entities & rules)
                                         \-> repositories (DB access behind interfaces)
```

- **`api/` (Presentation / Transport)**: Thin FastAPI routers, request/response schemas, dependency wiring, and HTTP status mapping only. **Routers must NEVER touch the database, ORM models, or `AsyncSession` directly.**
- **`services/` (Application / Use Cases)**: Orchestrates workflows, authorization scoping, transactions, and repository/ML interfaces.
- **`domain/` (Core Entities & Business Rules)**: Pure Python (`dataclasses`, `typing`, `enum`, `datetime`, `uuid`). **Zero framework imports** (no `fastapi`, `sqlalchemy`, `pydantic`, `redis`, or HTTP/DB drivers).
- **`repositories/` (Persistence)**: Abstract repository `Protocol`/interfaces (owned by domain/services boundary) and SQLAlchemy 2.0 async implementations. ORM models live in persistence, not in `domain/`.

---

## 3. Money & Ledger Rules

- **Integer minor units only**: All monetary values MUST be stored and computed as `int` in minor units (paise) and named with the `*_minor` suffix (e.g., `amount_minor: int`, `balance_minor: int`).
- **Never use `float` for money** anywhere in domain, services, persistence, API schemas, ML features involving exact monetary arithmetic, or frontend currency calculations.
- **Ledger-derived balances**: Wallet balances are derived from ledger entries, not maintained as arbitrary mutable columns.
- **Wallet transfers**: A transfer between two wallets MUST be recorded as two linked ledger rows sharing the same `transfer_group_id` (one debit/outflow, one credit/inflow).

---

## 4. Security & Multi-Tenant Isolation

- **Mandatory `user_id` scoping**: Every repository query, service operation, and API resource access MUST be scoped by `user_id`.
- **Isolation tests required**: Every feature that reads or mutates user-owned data MUST include automated tests proving User A cannot access, modify, or delete User B's data.

---

## 5. ML Architecture (`ml/`)

- All ML training, evaluation, feature pipelines, and model definitions live in `ml/`.
- **Reproducibility & versioning**: Training runs MUST be seeded, deterministic/reproducible, and produce versioned artifacts + evaluation metadata.
- **Swappable interfaces**: Expose clean interfaces (`Categorizer`, `Forecaster`, `AnomalyDetector`) so models can be swapped without changing `apps/api` business logic.
- **Offline training, artifact inference**: Training runs offline; `apps/api` inference loads a versioned artifact via the interface contract. Never train models inside API request handlers.

---

## 6. Transaction Ingestion

- All transactions arrive through a `TransactionSource` interface supporting:
  - `manual`
  - `csv`
  - `simulator`
- **No real bank APIs** or third-party bank scraping integrations.

---

## 7. Configuration & Secrets

- All configuration is loaded from environment variables via `pydantic-settings` (`apps/api/src/lumen_api/core/config.py`).
- **No secrets in Git**: Never commit `.env`, API keys, tokens, or credentials. Keep `.env.example` updated with safe placeholder values.

---

## 8. Code Quality, Tooling & CI

- **Backend (`apps/api`, `ml`)**:
  - `ruff` (linting & import sorting)
  - `black` (formatting)
  - `mypy` (**strict mode** enforced on `domain/` and `services/`)
  - `pytest` (unit & integration tests)
  - `pre-commit` hooks enabled
- **Frontend (`apps/web`)**:
  - `eslint`
  - `prettier`
  - `tsc --noEmit`
- CI (`.github/workflows/ci.yml`) must pass lint, type checks, and tests on every change.

---

## 9. Phase Completion Gate

Every development phase ends ONLY when:
1. All automated tests and linters/type checks pass.
2. A concise Architecture Decision Record (ADR) is added under `docs/adr/` (e.g., `docs/adr/ADR-0001-monorepo-and-architecture.md`) capturing key decisions, trade-offs, and consequences.

