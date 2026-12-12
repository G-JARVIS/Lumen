# ADR-0014: Single-Tenant Demo, Held-Out Replay, K-Count Retraining and the MLflow Lifecycle

- **Status**: Accepted
- **Date**: 2026-12-12
- **Amends**: ADR-0004 (ingestion), ADR-0006 (ML integration and active learning)
- **Amended by**: [ADR-0016](ADR-0016-demo-seed-safety-and-feedback-gate.md): seeding and reset (§1), promotion gate (§3)

The deployment runs one shared demo account. The multi-user schema, `user_id` scoping and the isolation tests are unchanged: every new table and query is user-scoped, and every new endpoint has an isolation test.

## 1. Closed registration and the demo account

### Decision
- **Registration flag.** `REGISTRATION_ENABLED` (pydantic-settings). When unset, registration is closed in `production` and open elsewhere. A closed `POST /auth/register` returns 403 `AUTH_REGISTRATION_CLOSED`, and `GET /auth/config` tells the UI to hide sign-up.
- **Seeding.** `python -m lumen_api.cli seed-demo|reset-demo` seeds one demo user from `DEMO_USER_EMAIL` / `DEMO_USER_PASSWORD` (`.env`, never committed). It creates bank, UPI, cash and credit-card wallets, two months of budgets and two goals. The command is idempotent: it purges the account's rows, then rebuilds them. *Since [ADR-0016](ADR-0016-demo-seed-safety-and-feedback-gate.md) §1 it only touches an account flagged `is_demo`, and deletes only after a confirmation and a verified backup.*
- **Sign-in.** "Enter demo" calls `POST /auth/demo`, which signs in on the server, so the password never reaches the browser.
- **Locked account.** The demo account cannot change its password or be deleted (`DEMO_ACCOUNT_LOCKED`). Both endpoints are new and work normally for other accounts.
- **Admin reset.** `POST /admin/demo/reset` is protected by `X-Admin-Token`, compared in constant time. With no `ADMIN_TOKEN` set the endpoint does not exist (404).

### Trade-off
A shared secret is used instead of a role column: there is no admin UI, and a role would change the user schema for one operator.

## 2. Held-out dataset replay

### Context
Simulator text is too clean to show how the categoriser behaves on unseen merchants. Replaying training rows would overstate accuracy.

### Decision
- **Pool** (`ml/data/replay.py build`, offline).
  - Rows come only from `final_test` and `merchant_heldout`.
  - A row is dropped if its normalised text **or** its merchant appears in any of `train`, `val`, `train_rebalanced` or `val_rebalanced`.
  - The pool is written as gitignored JSONL plus a manifest with the SHA-256 of every input and of the training files it was filtered against.
  - Measured: 26,129 held-out rows; 6,888 removed for text overlap, 3,293 for merchant overlap, and 6,225 as duplicate or empty texts; 9,723 kept (8,143 merchants).
- **Generator** (stdlib only, so the API can import it).
  - The simulator supplies the timeline: amounts, timestamps, wallets and direction per category.
  - Each simulated row takes the text of a pool row with the same true label. Merchant choice follows Zipf weights, so merchants recur.
- **`ReplaySource`** is a `TransactionSource` that never passes the label (`category_hint=None`).
  - True labels go to `replay_labels` (migration 0008, user-scoped, cascades with the user and the transaction).
  - Only `GET /demo/replay/accuracy` and Model Health read them, and they score the **first** prediction per row.
- **Modes.**
  - `POST /demo/replay` replays N days at once through the async batch import.
  - The paced live stream is pull-based. Row *i* falls due at `started_at + i·60/rate` and is stamped with that time. `POST /demo/replay/live/tick` (which the UI polls) ingests the rows now due. A compare-and-set cursor stops two ticks ingesting the same rows. No scheduler was added, because Redis-broker countdowns were measured to fire minutes late (ADR-0013).
- **Leakage test.** `ml/tests/test_replay_pool.py` fails if any pool row matches the training data, or if the pool or training files changed since the manifest. A mutation check confirmed it flags an injected training row.

## 3. Single-tenant retrain rule (replaces "N distinct users")

### Context
ADR-0006 admitted a correction into retraining only when at least 3 distinct users agreed on (merchant, label). A single-tenant deployment can never meet that rule.

### Decision
- **Rule.** A merchant qualifies once it has been corrected to the **same label at least K times** (`RETRAIN_MIN_CORRECTIONS`, default 3), whoever made the corrections.
- **Conflicts.** If one merchant reaches K for two labels, the label with more corrections wins. A tie leaves the merchant out.
- **Shared code.** The rule lives in `ml/models/categorizer/feedback_rule.py` (stdlib only), so the API (for display) and the trainer use the same code.
- **Promotion** (*superseded by [ADR-0016](ADR-0016-demo-seed-safety-and-feedback-gate.md) §2*)**.** The validation gate still decides: macro-F1 gain above the paired-bootstrap 1-SE, and no class dropping more than 3 points.

### Trade-off
One determined user can now steer a merchant's label. The gate limits the damage: a candidate that hurts validation is never promoted. In this mode the user's own corrected merchants are already fixed by their overrides, so what a promotion adds is generalisation to similar merchants. Undone corrections are excluded, as before.

## 4. MLflow lifecycle and manifest loading

### Decision
- **Tracking.** `ml/tracking.py` is driven by `OutputGuard.finalize()`. Every training and evaluation script logs params, numeric metrics, input-file SHA-256s, the git commit (read from `.git` with no git binary) and its output files to one local store: SQLite at `ml/mlflow/mlflow.db`, artifacts under `ml/mlflow/artifacts/`, both gitignored. A test enforces that every active script logs. The test suite runs with `LUMEN_MLFLOW=off`.
- **Registry.**
  - Every model is a version of `lumen-categorizer`; v3 was bootstrapped as version 1.
  - Every retrained candidate is registered and gets the `candidate` alias.
  - Only the gate moves `production`. Rollback moves `production` back to the version recorded as previous.
- **Manifest.** Whenever `production` moves, `ml/artifacts/categorizer/production.manifest.json` is written atomically. It holds the registry version, label, artifact path and SHA-256, metrics, thresholds (values and hash), data hashes, run id, git commit and previous version.
- **Trainer service.** A `trainer` service (ML image with MLflow and scikit-learn pinned to the API's 1.9.1) consumes a Celery `training` queue. The API worker never trains: the old in-worker retrain task imported pandas, which the API image does not have.
- **Retrain requests.** `POST /admin/ml/retrain` and `cli retrain` snapshot the active corrections into the task payload, so the trainer needs no database access.
- **API loading.**
  - The API loads the categoriser from the manifest only if the artifact's hash matches.
  - On a mismatch it keeps the last verified model (or the rules fallback) and reports `manifest_rejected` with the error.
  - The manifest is re-`stat`ed on use, so promotions and rollbacks apply without a restart.
  - `/health` and `GET /ml/model-health` report the served version. The API never contacts MLflow.
- **UI.** An `mlflow` compose service serves the UI on port 5000. Every ML container mounts `./ml` at `/app/ml`, so the absolute artifact paths MLflow stores stay valid.

### Consequences
- The registry, the manifest and the model binaries are local state, rebuilt with `python -m ml.registry.lifecycle bootstrap`. None of them is committed.
- A manifest written outside the trainer is still verified by hash, so a hand-edited or partial file is refused, not served.
- Model Health shows each user only their own corrections, band mix and online accuracy. Retrain history is reduced to aggregates, because its per-merchant detail spans all accounts.

## 5. Measured end to end (2026-12-12)

Details: [DEMO_WORKFLOW.md](../DEMO_WORKFLOW.md).

- **Bootstrap.** v3 became registry version 1 / `production` in 49.3 s (run `62325dce…`).
- **Replay.** 60 days gave 312 rows, stored and categorised in 13.4 s.
- **Retrain.** 21 corrections across 6 merchants that reached K=3. Retrain, gate and registration took 79.1 s.
- **Gate rejected** the candidate (version 2, run `1c17ce7c…`). Validation macro-F1 was identical: 0.995488 against 0.995488, with Δ 0 and noise 0. `production` and the manifest did not move.
- **Online accuracy** on held-out merchants with v3.0: auto-apply 77.9%, review 69.7%, suggest-only 0.0%.

**Known limitation.** The gate scores a fixed validation set that does not contain the demo's merchants. Corrections on new merchants therefore cannot show a measurable gain, and are not promoted. They do still help that user through the per-user merchant overrides (ADR-0006). Changing what the gate scores (for example, adding a held-out slice of corrected merchants) is a separate decision. *Resolved by [ADR-0016](ADR-0016-demo-seed-safety-and-feedback-gate.md) §2, which adds that slice and repeats the run.*
