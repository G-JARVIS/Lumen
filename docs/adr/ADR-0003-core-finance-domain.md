# ADR-0003: Core Finance Domain, Ledger Transfers, Budgets, Goals, Analytics, and Event Bus

- **Status**: Accepted
- **Date**: 2026-12-05

## Context

Lumen requires the core personal finance domain in `apps/api` covering wallets with ledger-derived balances and credit-card utilisation, transactions with filtering, cursor pagination, tags, and split transactions, atomic wallet-to-wallet transfers, monthly category budgets with threshold alerts and rollover, savings goals with wallet-linked contributions, financial analytics, and an in-process domain event bus—while strictly enforcing the layered architecture (`api -> services -> domain / repositories`), integer minor-unit (`*_minor`) arithmetic, and per-user (`user_id`) isolation.

## Decisions

1. **Ledger-Derived Balances & Explicit Transfer Direction**:
   - `TransactionModel` includes a `direction` column (`'inflow' | 'outflow' | None`) so that transfer legs (both having `type='transfer'` and positive `amount_minor > 0`) are unambiguously signed in SQL and domain logic.
   - `WalletService` computes `balance_minor = opening_balance_minor + signed_ledger_sum` dynamically from `transactions`, and derives `credit_utilization_percent` and `available_credit_minor` for `credit_card` wallets.
   - `POST /api/v1/wallets/{id}/transfer` atomically inserts both outflow and inflow rows sharing a `transfer_group_id` in one database transaction; deleting either leg via `DELETE /api/v1/transactions/{id}` deletes both legs sharing `transfer_group_id`.

2. **Tags, Split Transactions, and Cursor Pagination**:
   - Tags are stored normalized (trimmed, lowercased, deduplicated) in `transaction_tags` and splits in `transaction_splits`, with validation that `sum(split.amount_minor) == transaction.amount_minor`.
   - `GET /api/v1/transactions` uses deterministic keyset cursor pagination ordered by `(occurred_at DESC, id DESC)` with base64-encoded cursors.

3. **Monthly Budgets, Rollover, and Threshold Alerts**:
   - Monthly budgets (`budgets` table with `rollover_enabled`) compute `rollover_minor` dynamically from the previous month's unspent remainder (`max(0, prev_effective - prev_spent)`), ensuring accuracy if prior-month transactions change.
   - Threshold alerts (`warning_80` at 80%, `exceeded_100` at 100%) are evaluated using exact integer multiplication (`spent_minor * 100 >= effective_amount_minor * 80`).

4. **In-Process Domain Event Bus**:
   - `InProcessEventBus` dispatches `TransactionCreated`, `TransactionUpdated`, and `TransactionDeleted` events synchronously within the request lifecycle.
   - `BudgetService.handle_transaction_event` evaluates affected category budgets and creates deduplicated `Notification` rows via `reference_key`.

5. **Property-Based Invariant Verification**:
   - Hypothesis property-based tests verify that (1) transfers never change total net worth, (2) wallet balance equals opening balance plus signed ledger sum, and (3) deleting either leg of a transfer deletes both legs and restores balances.

## Consequences

- All monetary computations remain exact integer minor units; `domain/` remains 100% pure Python with zero framework imports; `api/` routers never import SQLAlchemy or repository modules.
- In-process event dispatch is simple and deterministic; if async/outbox background processing is needed later, `EventBus` protocol allows swapping the implementation without changing services.
