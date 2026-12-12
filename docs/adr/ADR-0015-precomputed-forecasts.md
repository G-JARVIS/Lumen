# ADR-0015: Precomputed Spending Forecasts

- **Status**: Accepted
- **Date**: 2026-12-12
- **Phase**: Phase 9d — Forecaster off the request path
- **Amends**: ADR-0007 §5 (caching and invalidation). Model choice, cold-start rule and Monte Carlo are unchanged.

## Context: the earlier violation
AGENTS.md §5 says "Never train models inside API request handlers". Since Phase 7, `GET /ml/forecast` and `GET /ml/budget-risk` did exactly that. The LightGBM forecaster has no shared artifact: it is fitted per user and per series. On every cache miss the handler fitted 3–5 quantile models for the total and again for each category. Every transaction change emptied the cache, so the next dashboard load paid for the fit.

The fit was also synchronous inside an async handler, so it blocked the whole API process. An unrelated `/health` call (57 ms median when idle) took up to 1.9 s while one forecast was computed.

The completion audit found this by reading the code. This ADR measures it and removes it.

## Decision
1. **Split write from read.**
   - `ForecastPrecomputeService` is the only application code that runs a fitting forecaster. The Celery task `lumen.ml.precompute_forecast` calls it in the API worker.
   - `ForecastService` (behind the endpoints) can build only the moving-average baseline.
2. **One stored run per user.** `forecast_snapshots` (migration 0009) holds 90 days of daily P10/P50/P90 for the total and each category, with data sufficiency, model version, input hash, `computed_at` and compute time. A horizon of *h* days is the first *h* stored days. That equals a direct *h*-day forecast, because the fit does not depend on the horizon (tested).
3. **The input hash decides freshness.** It is a SHA-256 over the daily expense series (total and per category), the model version and the stored horizon. Every read recomputes it, so a change is noticed even if no event was published. *Amended below: the hash is now remembered per version of the data.*
4. **Content-addressed cache.** Redis keys are `ml:forecast:{user_id}:{model_version}:{input_hash}`. A key can only hold the forecast for those inputs, so nothing needs invalidating.
5. **Three states in the API.**

   | `status` | Served | When |
   |---|---|---|
   | `ready` | The stored run | Its hash matches the current inputs |
   | `stale` | The previous run, with its `computed_at`; refresh requested | Inputs changed |
   | `computing` | 28-day moving average, `low_data_confidence = true`; refresh requested | Nothing stored, or another model version |

   A stale run is labelled rather than replaced by the baseline. One new purchase should not swap the model's forecast for a cruder one for a few seconds.
6. **Triggers and debounce.** Import completion, categorisation, and transaction create, update and delete request a refresh. So does a read that finds stale or missing results.
   - The first request sets a per-user Redis key and queues the task with a countdown of `FORECAST_REFRESH_DEBOUNCE_SECONDS` (default 10). Later requests in the window are absorbed.
   - The task releases the key when it starts, so writes made during a run queue another one.
   - The task skips the fit when the hash and model version are unchanged.
7. **Budget risk is simulated on read.** The ADR-0007 Monte Carlo runs over the stored category quantiles and the live budgets. It fits nothing, and a budget edit shows immediately. The result is cached until budgets, inputs or the date change.
8. **Inline fallback.** Without Celery (tests, local runs without a worker) a write computes immediately, inside that write request. Reads never compute in any mode. Deployments must run Celery, as Docker Compose does, for the rule to hold for writes too.

### Enforcement
- A test makes `LGBMRegressor.fit` and the fitting forecasters raise during a request: any request in Celery mode, any GET in inline mode.
- An architecture test stops the routers and the read service importing LightGBM, statsmodels or the fitting forecasters.

## Measured
Docker Compose on one laptop, Postgres and Redis. Simulator users, `salaried`, seed 42, 8 categories, 4 budgets. The 90-day user has 443 rows and the 365-day user 1,683 (the simulator ends today, so counts differ slightly from the 437 and ~1,700 quoted in earlier phases). Times are client-side, in ms, p50 / p95.

| Endpoint | Path | 443 rows | 1,683 rows |
|---|---|---|---|
| `/ml/forecast` | **Before**, cache miss (n=10) | 1088 / 1219 | 1943 / 2093 |
| | After, stored row, Redis empty (n=30) | 34 / 41 | 48 / 142 |
| | After, nothing stored: baseline (n=30) | 44 / 64 | 111 / 185 |
| | **Before**, cache hit (n=30) | 7.7 / 10.5 | 7.3 / 11.2 |
| | After, Redis hit (n=30) | 31 / 39 | 46 / 121 |
| `/ml/budget-risk` | **Before**, cache miss (n=10) | 360 / 418 | 747 / 912 |
| | After, stored row, Redis empty (n=30) | 69 / 98 | 99 / 164 |
| | After, nothing stored: baseline (n=30) | 65 / 110 | 115 / 235 |
| | **Before**, cache hit (n=30) | 8.0 / 12.9 | 8.0 / 11.8 |
| | After, Redis hit (n=30) | 25 / 38 | 36 / 50 |

| Worker and freshness | 443 rows | 1,683 rows |
|---|---|---|
| Task, full compute, 5 runs (p50; range) | 2.27 s; 2.09–2.57 | 3.27 s; 2.82–3.88 |
| Task, inputs unchanged (1 run) | 48 ms | 222 ms |
| Write until the forecast is `ready` again (3 runs, 10 s window) | 12.6–13.2 s | 13.3–14.2 s |
| `/health` during a compute, p50 / max | 82 / 177 ms | 77 / 159 ms |

Both users have 60 or more days of history, so both get `lightgbm_quantile` with `data_sufficiency = sufficient`. After a write both go `stale` → `ready`.

## Consequences
- **Reads that used to fit are faster at p50: 32–40 times for the forecast, 5–7 times for budget risk**, and no read blocks the process.
- **Cache hits are 3–6 times slower** (about 8 ms to 25–46 ms). That is the price of hashing the history on every read, and it grows with the number of expenses. Slimming the series query cut it by a third to a half. If histories get much larger, keep a per-user input version that writes bump, and hash only in the worker. *(Largely addressed by the amendment below.)*
- **A forecast trails the data** by the debounce window plus the compute. The UI shows "Updating" or "Computing" and polls every 5 s until the result is ready.
- **The worker does more CPU work in total.** It always computes 90 days for every category, whether or not anyone looks. The default window means at most about one run per user every 10 s.
- **Changing the model** changes `LightGBMForecaster.version`. Every stored run then stops matching, and users see the baseline until their next refresh.

### Defects found on the way
- **The worker's Redis cache never worked after its first task.** The cache client is process-wide, but each Celery task runs in its own event loop. From the second task on, every call failed with "Event loop is closed" and fell back to the worker's own memory. The old invalidation after categorisation therefore often never reached the API, which could serve an outdated forecast for up to the 1 h TTL. The client now follows the running loop (tested).
- **A freshly built API image could not run the worker.** Celery 5.7 pulls in a kombu that needs redis-py 6.1 or later, while `apps/api` capped it below 6. The pin is now `>=6.1,<7`, as in the trainer.
- **With Redis down, one Celery send blocked its request for 64–80 s.** `retry=False` covers publishing, not the result backend, which retried 20 times. Retries are now capped app-wide (7–9 s for the send itself). Forecast refreshes are sent from a thread with a 1 s limit, and a failed send holds the debounce key for `2 × window + 30` s, so an outage does not cost a wait on every write. Categorisation and retrain dispatches still wait out the 7–9 s. Measured on the host with an unreachable Redis, not by stopping Redis in the live stack.

## Amendment (2026-12-12): remember the input hash per data version

**Problem.** Every read loaded and hashed the user's whole expense history, even when nothing had changed.

**Decision.** `users.expense_version` (migration 0011) is a random token. Database triggers renew it in the same transaction as any insert, update or delete on the user's `transactions` or `transaction_splits`, the only tables the hash depends on. A read fetches the token and looks up `ml:forecast_inputs:{user_id}:{model_version}:{schema}:{horizon}:{token}` in Redis. Only if that is missing does it load and hash the history. The input hash still decides freshness; the token only says whether it has to be recomputed.

- **Triggers, not application code.** They cover every writer, including cascades, bulk updates and psql, so a new write path cannot forget to bump the version.
- **A token, not a counter.** Restoring a backup would rewind a counter to values Redis may already hold for different data.
- **Staleness tests.** Nine kinds of write (ORM, bulk SQL, splits, wallet cascade, category set-null) each renew the token, leave other users' tokens alone, and give the same hash as a full recomputation. They pass on SQLite in the test suite, and were run against the real triggers on a scratch Postgres database.

**Measured** on the live stack. The two paths alternated within one run (200 reads each, p50 / p95 in ms), because the machine's speed drifted between runs. The forecast is a Redis hit in both.

| Read | Hashing every time | Version token | Authentication alone |
|---|---|---|---|
| Forecast, 443 rows | 14.1 / 22.1 | 9.5 / 15.0 | 4.4 / 6.7 |
| Budget risk, 443 rows | 13.3 / 20.1 | 8.5 / 13.5 | 4.4 / 6.7 |
| Forecast, 1,683 rows | 21.8 / 111.0 | 10.2 / 18.1 | 4.7 / 7.9 |
| Budget risk, 1,683 rows | 19.9 / 113.8 | 8.8 / 13.9 | 4.6 / 6.8 |

Read time no longer grows with the history. The first read after a write still hashes.

**Cost.** The trigger takes about 0.6 ms for a one-row write and 1.8 ms for a statement touching all of an account's rows. Concurrent writes by one user queue on that user's row until the first commits. Six concurrent writers ran 120 transactions without a deadlock.
