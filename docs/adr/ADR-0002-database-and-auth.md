# ADR-0002: Database Schema, System Category Seed, and Authentication Architecture

- **Status**: Accepted
- **Date**: 2026-12-05

## Context

Lumen requires a relational schema supporting multi-tenant personal finance tracking (wallets, hierarchical categories, ledger transactions, budgets, goals, recurring rules, imports, notifications, audit logging) and offline/online ML prediction tracking (`ml_predictions`, `ml_feedback`, `model_versions`), alongside secure user authentication and strict per-user data isolation.

## Decisions

1. **SQLAlchemy 2.0 Async + Alembic**:
   - All 15 tables are modeled in `lumen_api.repositories.models` using typed `Mapped` columns, `CHECK` constraints (enum-like values, positive `amount_minor > 0`, non-negative `credit_limit_minor`), foreign keys, and composite indexes `(user_id, occurred_at)` and `(user_id, category_id)` on `transactions`, plus `UniqueConstraint("user_id", "row_hash")` for idempotent imports.
   - `JSON().with_variant(JSONB(), "postgresql")` is used for `explanation`, `metrics`, and `metadata_json` so production PostgreSQL uses native `JSONB` while CI/local SQLite tests run without a Postgres dependency.
2. **Deterministic Indian System Category Seed**:
   - Migration `0001_initial_schema` seeds 14 top-level categories (`Food & Dining`, `Groceries`, `Transport`, `Shopping`, `Bills & Utilities`, `Rent`, `Entertainment`, `Health`, `Education`, `Travel`, `Investments`, `Income`, `Transfers`, `Others`) and their subcategories using deterministic `uuid5` identifiers.
3. **Authentication & Refresh Token Rotation**:
   - Passwords are hashed with Argon2id (`argon2-cffi`).
   - Access tokens are short-lived HS256 JWTs (`15` minutes default).
   - Refresh tokens are opaque random secrets stored as SHA-256 hashes in `refresh_tokens` and delivered in `httpOnly`, `SameSite=Lax` cookies. Each `/refresh` rotates the token within a `family_id`; replaying a revoked token revokes the entire family.
4. **Rate Limiting & Error Format**:
   - Auth routes enforce rate limiting via a `RateLimiter` protocol (`RedisWithFallbackRateLimiter` using Redis in runtime and falling back to an in-memory sliding window when Redis is unavailable).
   - Amended by ADR-0018: sign-in attempts and session refreshes have separate buckets, and a rotated refresh token keeps working for a 10-second grace period.
   - FastAPI exception handlers normalize `DomainError`, `RequestValidationError`, and `HTTPException` to `{"error": {"code", "message", "details"}}`.
5. **Layering & Service Factories**:
   - Repository `Protocol`s live in `domain/repositories.py`; `services/factories.py` constructs service instances with SQLAlchemy repositories so `api/` routers never import `sqlalchemy` or `lumen_api.repositories`.

## Consequences

- Cross-user isolation is enforced in every repository query via `user_id` predicates and verified by automated tests.
- Tests execute quickly in-memory via `aiosqlite` in CI while targeting PostgreSQL 16 in Docker Compose.
