# ADR-0010: Pipeline Ordering, Event-Day Alert Cap, Evaluation Safety and Duplicate Floor (Phase 8c)

- **Status**: Accepted
- **Date**: 2026-12-09
- **Amends**: ADR-0008 (anomaly and recurring detection), ADR-0009 (alert gating)

## Context
The Phase 8b review found five problems in the insight pipeline and the tooling around it:
- The daily alert cap was keyed on the wall-clock day an alert was created. A 90-day backfill therefore produced at most 2 alerts in total.
- Categorisation and insight analysis ran as independent Celery tasks. An uncategorised transaction was analysed as `Others`, and after 8b's gating that meant it never produced an amount-spike alert.
- `ml.models.anomaly.evaluate` re-tuned thresholds and overwrote committed config and artifacts in place. It then crashed on a cp1252 console, leaving those files half-written.
- API tests required a reachable Redis.
- The Phase 8c Docker run showed that concurrent analysis tasks for one user can race when creating the same recurring candidate.

## Decision
- **Event-day cap.**
  - `users.timezone` is a new column (default `Asia/Kolkata`, migration `0005`).
  - The cap counts insights whose *transaction* `occurred_at` falls on the same local day in the user's timezone.
  - Re-analysing a transaction stays idempotent.
- **Ordering.**
  - New transactions are dispatched as `chain(categorize.si, analyze.si)`.
  - In-process, `InsightService` handles a `TransactionCategorized` event instead of `TransactionCreated`.
  - Re-categorisation (`force=True`) does not re-analyse.
- **Evaluation safety.**
  - Evaluation and training scripts write to `ml/artifacts/_scratch/` by default.
  - Only `--promote` updates committed files. It shows a diff and asks for confirmation (`--yes` skips the prompt for CI).
  - Re-tuning is opt-in (`--retune`) and preserves every committed config key.
  - Console output is UTF-8.
- **Hermetic tests.**
  - `cache_backend` defaults to an in-memory cache.
  - The Redis client has short timeouts and a circuit breaker.
- **Duplicate floor and wording.**
  - New config key `duplicate_min_amount_minor` (default 50 000 = Rs 500). The duplicate rule ignores amounts below it.
  - Duplicate alerts read "Possible duplicate: …"; burst alerts read "Unusually many transactions: …".
- **Recurring upsert race.** On `IntegrityError` from `uq_recurring_candidates_user_merchant`, the insert is rolled back and the concurrent winner's row is updated.

## Consequences
- Backfilled history now produces alerts spread across event days (at most 2 per local day), instead of 2 in total.
- An amount-spike alert can no longer be lost to `Others` because analysis ran first. One visible effect is that fuel false alarms (Transport baseline) now appear in the Docker run.
- Running an evaluation can no longer silently change production thresholds.
- On synthetic held-out users, the Rs 500 duplicate floor:
  - cuts duplicate-charge event recall from 100% to 45%;
  - cuts production event recall from 63.3% to 57.0%;
  - leaves FP/user/month unchanged at 0.40.

  The simulator's injected duplicates are mostly small, and it never generates legitimate repeat small purchases. So the floor's benefit is unmeasured, and the floor value should be revisited with real data.
- Fuel false alarms remain: fills spread across three brands never reach `min_merchant_txns`. A merchant-group baseline is proposed but not applied.
