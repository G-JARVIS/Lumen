# ADR-0013: Phase 9b — Direction-Aware Categorisation, Async Imports, Auth Limits, Demo Personas

- **Status**: Accepted
- **Date**: 2026-12-10
- **Amends**: ADR-0005 (categorizer selection), ADR-0006 (ML integration), ADR-0004 (ingestion)

## 1. Direction-aware categorisation

### Context
The Phase 9 smoke run showed salary credits labelled *Bills & Utilities* and *Transfers*, so the Money River listed an expense category as an income source.

The categoriser reads only the narration. It cannot see whether money came in or went out, and none of its training, validation or test datasets record a direction.

### Decision
- **Restrict labels by direction at inference.** The API passes each transaction's direction (income means credit, expense means debit).
  - Credits may be `Income`, `Transfers`, `Investments` or `Others`.
  - Debits may be anything except `Income`.
- **Renormalise.** Calibrated probabilities are cut to the allowed set and rescaled. If the model put no mass on any allowed label, the result is a low-confidence `Others`.
- **Rules layer.**
  - Credit-only rules map salary/payroll/stipend and interest/dividend narrations to `Income`.
  - A merchant rule whose label the direction rules out counts as unmatched.
- **Review policy** (thresholds v3.1). A *direction conflict* (the unrestricted top label was ruled out) is never auto-applied.
- The model artifact is unchanged. `predict()` without a direction behaves exactly as before, and a test pins this.

### Measured
Source: `ml/reports/categorizer_direction_eval.md`.

| Set | Credits labelled as spending | Macro-F1 | ECE |
|---|---|---|---|
| Persona stream (true direction, 11,666 rows), before | 27/150 | 0.5239 | 0.1854 |
| Persona stream, after | **0/150** | 0.5644 | 0.1765 |

- Persona stream review policy: auto-apply share unchanged at 91.0%, precision 0.8121 → 0.8212.
- On the frozen test and validation sets no row gets worse, and 10–25 rows per set get better. Validation ECE goes from 0.0016 to 0.0017–0.0023.
  - These "after" numbers take direction from the gold label, which makes them an upper bound.
- **Live stack**, fresh user, 90-day import: the Money River's only income source is `Income`.

### Rejected
A refund/cashback → `Others` credit rule. The training data labels refunds and cashback `Income`, so the rule made 73 frozen-test rows wrong.

### Consequences
- **Known limitation of a text-only model.** Direction is applied, not learned. It should become a training feature at the next retrain, which needs datasets that record it. The refund convention should be revisited then too.
- `POST /ml/categorize` accepts an optional `type` (income/expense) for live suggestions.

## 2. Async batch import

### Context
A simulator or CSV import stored its rows and then published one `TransactionCreated` per row, inside the request. Each row went through its own categorise-then-analyse chain, and each analysis reloaded the user's whole history. A 437-row import answered after 226.3 s and was fully processed after 228.3 s. Budget checks ran before categorisation, so imported rows never reached a budget.

### Decision
- **Store, then hand off.** `POST /demo/simulate` and `POST /ingestion/csv/confirm` bulk-insert the deduplicated rows, mark the batch `processing` and return **202** with the batch.
  - The batch goes to one Celery task, `lumen.ingestion.process_import_batch`.
  - If there is no broker, or enqueueing fails, it is processed inline before the response (tests, local runs).
  - Imports no longer emit per-row events.
- **`ImportBatchProcessor`**, in services:
  1. Categorises the batch in chunks of 256: one model call (`predict_detailed` over the chunk) and one commit per chunk.
  2. Once all rows are categorised: insights and recurring detection in one pass, budget alerts once per month for the categories the batch touched, and one forecast-cache invalidation.
  3. Marks the batch completed, or failed with the error.
- **Batch logic shares the per-transaction code.**
  - `MlService._predict_many` serves both the single and the bulk path. Overrides, seen merchants and categories are loaded once per call.
  - `InsightService` splits into `_build_context` (history, recurring upsert, timezone) and `_score_and_store` (score, suppression, weight, dedupe, daily cap).
  - `analyze_transaction` and `analyze_batch` both use them.
- **Progress endpoint.** `GET /api/v1/imports/{batch_id}` returns status, total/imported/processed rows and errors. It is user-scoped; another user's batch is 404.
- **Crash safety.**
  - Migration 0007 adds `processed_rows`, `lease_owner` and `lease_expires_at`.
  - A worker takes a 60 s lease with one conditional UPDATE and renews it every chunk. Only the lease holder writes, and the owner token is unique per task run.
  - Rows that already have a prediction are skipped, so a resumed batch never writes a row twice.
  - The task uses `acks_late` and `reject_on_worker_lost`. On start-up each worker re-enqueues batches still `processing`.
  - A run that finds a live lease waits for it to lapse (polling every 5 s, up to 3 leases) before falling back to a Celery retry. A countdown retry on the Redis broker was measured to fire about 3 minutes late (due 13:29:57, ran about 13:33:04).
- **UI.** A shell-level `ImportWatcher` polls each running import every second and shows one updating toast ("Categorising 256 of 437 transactions…"). It refreshes the affected queries once the batch completes, then stops polling. Settings also shows a progress bar.

### Measured
| | Response | Fully processed |
|---|---|---|
| Live stack, 437 rows, 90-day import, before | 226.3 s (201) | 228.3 s |
| Live stack, after (first run) | 0.7 s (202) | 7.8 s |
| Live stack, after (final code) | 0.4 s (202) | 3.5 s |

- Totals, the 8 insights, the 4 recurring candidates and the Money River income sources are identical before and after.
- **Worker killed mid-batch** (`docker kill`, 1,718 rows):
  - At the kill: 256/1718 processed, with 256 predictions for 256 distinct rows.
  - After restart the batch completed 65.4 s after the kill: 1,718 predictions for 1,718 distinct rows, 7 insights, 0 duplicate insights.
- **Tests.** Equivalence of batch and per-transaction processing on the same rows with injected anomalies covers predictions, classifications, insights and recurring candidates. One process: batch 3.3 s, sequential about 63 s.
  - Also tested: a simulated worker death between chunks resumes without duplicates; a live lease blocks a second worker; a late duplicate delivery is a no-op; user isolation on the endpoint; Celery dispatch with fallback to inline when the broker is down.

### Consequences
- Clients must treat 202 as "stored, still processing" and poll `/imports/{id}`. The web app does this; the API is not yet versioned for other clients.
- Batch analysis scores every expense against the final, fully categorised history. The old per-row path could score a row before later rows were categorised. Results are deterministic now.
- A crashed batch resumes after at most one lease (60 s) plus processing time. `IMPORT_CHUNK_SIZE` and `IMPORT_LEASE_SECONDS` are configurable.
- SMS ingestion uses the same path (single-row batch) and keeps its 201.
