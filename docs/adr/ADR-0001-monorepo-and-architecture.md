# ADR-0001: Monorepo Structure, Layered Architecture, and Core Invariants

- **Status**: Accepted
- **Date**: 2026-12-05

## Context

Lumen is an AI-powered personal finance manager built as a production-grade portfolio project. Early architectural discipline is required to keep financial invariants safe, enforce strict user data isolation, and isolate ML training/artifacts from the request path.

## Decisions

1. **Monorepo Layout**: Organized into `apps/web` (React + TS + Vite + Tailwind + shadcn/ui), `apps/api` (FastAPI + Python 3.11 + Pydantic v2 + SQLAlchemy 2.0 async + Alembic), `ml/` (offline training, evaluation, artifacts), `infra/`, and `docs/`.
2. **Backend Clean Layering**: Enforced unidirectional flow `api -> services -> domain <- repositories`, with `domain/` containing zero framework imports and `api/` routers never accessing the database directly. Automated AST tests enforce these boundaries.
3. **Integer Minor Units**: All monetary amounts are stored and computed in integer paise (`*_minor`); floating-point arithmetic is prohibited for money.
4. **Ledger-Derived Balances & Double-Entry Transfers**: Wallet balances are computed from ledger entries. Transfers create two linked rows sharing a `transfer_group_id`.
5. **User Isolation**: Every query is scoped by `user_id`, backed by mandatory cross-user isolation tests.
6. **ML & Ingestion Boundaries**: ML exposes swappable interfaces (`Categorizer`, `Forecaster`, `AnomalyDetector`) with offline seeded training and versioned artifacts; transactions enter via `TransactionSource` (`manual`, `csv`, `simulator`).
7. **Tooling & CI**: Enforced `ruff`, `black`, `mypy` (strict on `domain/` and `services/`), `pytest`, `eslint`, `prettier`, and GitHub Actions CI from day one.

## Consequences

- Slightly higher upfront boilerplate (interfaces, DTO boundaries, architecture tests) in exchange for strong type safety, testable business rules, and zero coupling between domain logic, persistence, and ML models.

