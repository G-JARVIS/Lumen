# ADR-0011: Frontend Data Contract Additions (Phase 9, Stage 0)

- **Status**: Accepted
- **Date**: 2026-12-09
- **Amends**: ADR-0006 (ML integration), ADR-0010 (event-day timezone)

## Context
Before building the Phase 9 frontend, its widgets were checked against the API response schemas. Three needs had no data source, and the project rule is that no widget may fake data:
- **Prediction per transaction.** Transaction rows, confidence and review chips, and the Why drawer need band, confidence, margin, ambiguity, unseen score, explanation and model version for any transaction. `GET /transactions` returned only `needs_review: bool`; the fields existed only on `/ml/review-queue` items.
- **Per-day totals.** The Heat Calendar and the actuals line of the Forecast Ribbon need income/expense per calendar day. No endpoint returned them.
- **Money flows.** The Money River Sankey needs income → wallet → category totals. No endpoint returned them.

A health score (shown in the UX reference) also has no source. It was **dropped** from Phase 9 rather than invented in the browser.

## Decision
- **`TransactionResponse.prediction`** (nullable) holds the latest `ml_predictions` row: `prediction_id, predicted_label, confidence, margin, band, is_ambiguous, unseen_score, explanation, model_name, model_version, created_at`.
  - It is returned by list, get, create and update.
  - `TransactionService` depends on a narrow `TransactionPredictionReader` Protocol. It loads predictions for a whole page in **one** user-scoped query (`get_latest_predictions_for_txns`; newest wins).
  - `explanation` is exposed as `list[str]` (the stored `top_features`), the same as on the review queue.
  - Transfers are never categorised, so their prediction is `null`.
- **`GET /api/v1/analytics/daily?start_date&end_date`** returns one row per **local calendar day** (in `users.timezone`): `income_minor, expense_minor, transaction_count`.
  - Every day in the range is present. Transfers are excluded.
  - The default range is the last 90 days; the maximum is 400 days.
- **`GET /api/v1/analytics/flows?start_date&end_date`** returns Sankey `nodes` and `links`: income category → wallet → expense category.
  - Expense allocation is split-aware (the same rule as the category breakdown). Transfers are excluded.
  - No synthetic nodes are added, so a wallet's inflow and outflow need not balance. A wallet node's total is the larger of the two.
  - The default range is the current local month to date.
- **Timezone helpers** (`resolve_timezone`, `local_date`, `local_days_window_utc`, `event_day_window_utc`) moved from `insight_service` to `services/timezones.py`, so the alert cap and the daily analytics share one definition of "a user's day".

## Consequences
- Every new path is scoped by `user_id`, and isolation tests cover each one: the repository returns nothing for another user's transaction ids, and user B's daily/flows responses are empty. A query-count test shows listing 3 or 12 transactions costs the same number of queries; a per-row implementation fails it (7 → 16).
- API suite: 60 passed (51 before + 9 new). `mypy --strict` on domain/services is clean.
- **Known inconsistency (deferred):** `/analytics/monthly-trend` and the forecaster's daily series bucket by **UTC** day, while `/analytics/daily` uses the user's local day. In IST, transactions between 00:00 and 05:30 local time are assigned to different days by the two. Changing the forecaster would alter a verified model's inputs, so it needs its own re-evaluation.
- The insight `payload` is still an untyped dict. The frontend validates it with Zod at the boundary; a typed payload schema is a later improvement.
