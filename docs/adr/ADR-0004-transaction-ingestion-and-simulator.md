# ADR-0004: Transaction Ingestion Abstraction, CSV Import, Demo Simulator, and SMS Alert Parser

- **Status**: Accepted
- **Date**: 2026-12-05

## Context

Lumen requires a unified transaction ingestion pipeline that supports CSV bank statements, deterministic demo/simulator data, and pasted Indian UPI/bank SMS alerts without duplicating normalisation, deduplication, batch tracking, or domain event emission across adapters—while preserving the strict layered architecture (`api -> services -> domain / repositories`), integer minor-unit (`*_minor`) arithmetic, and per-user (`user_id`) isolation.

## Decisions

1. **`TransactionSource` Protocol & `IngestionService`**:
   - Defined `TransactionSource.fetch() -> Iterable[RawTransaction]` in `lumen_api.ingestion.base`.
   - Adapters (`CsvStatementSource`, `SimulatorSource`, `SmsAlertSource`) are pure translators with zero database, deduplication, or business logic.
   - `IngestionService` normalises timestamps (UTC) and merchants, computes deterministic SHA-256 `row_hash` values (including a per-batch occurrence counter so legitimate identical rows in the same file are preserved while re-uploads are idempotent), creates an `ImportBatch` record, skips existing `row_hash`es scoped by `user_id`, persists new rows via `TransactionRepository.create_many_for_user`, and emits `TransactionCreated` on `EventBus` for each persisted transaction.

2. **CSV Statement Ingestion (`CsvStatementSource`)**:
   - `POST /api/v1/ingestion/csv/upload` accepts multipart, JSON, or raw CSV payloads without requiring additional third-party multipart dependencies, auto-detects delimiter (`,`, `;`, `\t`, `|`) and date format, and returns headers plus a suggested `CsvColumnMapping` for client confirmation.
   - Supports both single `amount` columns (signed or paired with `type`) and separate `debit` / `credit` columns, parsed strictly via `Decimal` into integer paise (`amount_minor`).
   - `POST /api/v1/ingestion/csv/preview` normalises the first 20 rows and flags duplicates against existing `user_id` transactions.
   - `POST /api/v1/ingestion/csv/confirm` performs idempotent import and returns `duplicates skipped: N`.

3. **Reusable Indian Transaction Simulator (`ml/data/simulator.py` & `SimulatorSource`)**:
   - Built `ml/data/simulator.py` as a dependency-free, seeded, deterministic module supporting `student`, `salaried`, and `freelancer` personas with realistic Indian UPI/POS/NEFT/IMPS/ACH narrations, fixed-day salary/rent/subscriptions, weekend and festival spikes, noisy text, and labelled anomalies (`is_anomaly`).
   - `POST /api/v1/demo/simulate` ingests `days` of simulated transactions across wallets (auto-provisioning standard Indian wallets when the user has none).
   - `GET /api/v1/demo/stream` streams simulated transactions over Server-Sent Events (`text/event-stream`) when `settings.demo_stream_enabled` is true.

4. **SMS Alert Parser (`SmsAlertParser`)**:
   - Regex-based parser converting pasted Indian bank/UPI SMS alerts into `RawTransaction` (using `Decimal` -> integer paise) exposed via `POST /api/v1/ingestion/sms`.

## Consequences

- Adding new transaction sources only requires implementing `TransactionSource.fetch() -> Iterable[RawTransaction]`; deduplication, `ImportBatch` auditing, and `TransactionCreated` budget-alert triggers are inherited automatically.
- `ml/data/simulator.py` can be reused directly by offline ML training and evaluation pipelines in Phase 4+.
