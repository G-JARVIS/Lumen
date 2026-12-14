# Demo workflow: replay, review, retrain, gate

This page shows how the single-tenant demo runs end to end: held-out evaluation rows are replayed as transactions, corrected in the Review Stack, used for a gated retrain, and served by version. The design decisions are in [ADR-0014](adr/ADR-0014-single-tenant-demo-replay-and-model-lifecycle.md); seed safety and the current retrain gate are in [ADR-0016](adr/ADR-0016-demo-seed-safety-and-feedback-gate.md) and [ADR-0020](adr/ADR-0020-audit-log-stable-gate-and-fresh-clone.md). For a recording, follow [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

**All data is simulated, or replayed from held-out public datasets; there is no real bank data.** About 80% of the replayed text comes from Lumen's own simulator and the rest from the public datasets.

```mermaid
flowchart LR
    subgraph Offline["ml/ (offline)"]
        DS[("Public datasets + Lumen simulator<br/>train · val · final_test · merchant_heldout")]
        TR["Training<br/>TF-IDF + LinearSVC"]
        POOL["Replay pool<br/>held-out rows whose text and merchant<br/>appear in no train/val file"]
        DS --> TR
        DS --> POOL
    end

    subgraph Registry["MLflow (local store, UI on :5000)"]
        RUNS["Runs<br/>params · metrics · data hashes · git commit · artifacts"]
        REG["lumen-categorizer<br/>versions + aliases<br/>candidate / production"]
        RUNS --> REG
    end

    subgraph Trainer["trainer service (Celery 'training' queue)"]
        GATE{"Two-check gate<br/>held-out corrections: exact test p < 0.05<br/>global validation: no drop beyond 1-SE,<br/>no class drop > 3 pts"}
    end

    MAN[["production.manifest.json<br/>version · artifact SHA-256 · metrics<br/>thresholds · data hashes"]]

    subgraph API["apps/api (no MLflow dependency)"]
        LOAD["Manifest loader<br/>hash check, reload on change<br/>/health · Model Health"]
        FEED["Replay feed<br/>N days at once or paced live<br/>(simulator timeline + held-out text)"]
        CAT["Categorise<br/>auto-apply · review · suggest-only"]
        RS["Review Stack"]
        FB[("ml_feedback")]
        LBL[("replay_labels<br/>hidden true labels")]
        MH["Model Health<br/>band mix · correction rate<br/>online accuracy per band"]
    end

    TR --> RUNS
    REG -- "alias moves" --> MAN
    MAN --> LOAD --> CAT
    POOL --> FEED
    FEED -- transactions --> CAT --> RS --> FB
    FEED -- "true labels (evaluation only)" --> LBL
    FB -- "K-count rule: same merchant → same label ≥ K times<br/>snapshot split into train / held-out" --> GATE
    GATE -- "every candidate" --> REG
    GATE -- "passed: move production" --> MAN
    LBL --> MH
    CAT --> MH
    LOAD --> MH
```

## What is simulated and what is real

| Part | Status |
|---|---|
| Money | **None is real.** No bank is connected; there are no real accounts or balances. |
| Amounts, dates, times, wallets (bank, UPI, cash, credit card), income vs expense | **Simulated** by `ml/data/simulator.py` and `ml/data/household.py` (seeded; `balanced` persona by default, `stretched` in Settings). The runs measured below used the earlier `salaried` persona, so their figures do not describe today's default. |
| Transaction text (narrations, merchant names with their typos) | **About 80% simulated, the rest from public datasets.** Over 20 replays of 60 days (measured 2026-12-13), 81.3% of rows came from Lumen's simulator, 13.0% from `mitulshah`, 4.2% from `arunagirinathan` and 1.5% from `expense_tracker_002`. All of it comes from the held-out evaluation splits: `final_test` (mixed) and `merchant_heldout` (simulator only). A row is dropped if its normalised text or merchant appears in any training or validation file. |
| True category of a replayed row | **The label in the evaluation data**: set by the simulator for simulated rows, and by the dataset for public ones. It is stored in `replay_labels` and never shown to the app; it is only used to measure online accuracy. |
| Corrections in the Review Stack | **Real interactions** with the app. In the measured run below, a script played the reviewer and used the hidden labels to pick the right category. |
| Categoriser, confidence bands, retraining, validation gate, registry, manifest, hash check | **Real code**, the same paths a production deployment would run. |
| Validation data used by the gate | **Mixed.** The fixed `val_rebalanced` set has 12,026 rows: 8,339 from public datasets and 3,687 from the simulator. None of them shares a merchant with the replay pool. The gate also uses a held-out part of the corrections themselves. |
| Demo account | One shared account flagged `is_demo`, seeded by `python -m lumen_api.cli seed-demo`; registration is closed. |

## Run it

```bash
# 1. Stack, including the trainer and the MLflow UI
docker compose up --build -d      # also applies the database migrations

# 2. One-off: download the datasets, train, register the model, build the replay pool
docker compose run --rm trainer python -m ml.registry.setup

# 3. Demo account (DEMO_MODE_ENABLED=true, DEMO_USER_*, ADMIN_TOKEN in .env)
docker compose exec api python -m lumen_api.cli seed-demo
```

`seed-demo` and `reset-demo` only touch an account flagged `is_demo`. If the demo email already belongs to an unflagged account, they refuse. If that account really is disposable, adopt it once (this deletes nothing):

```bash
docker compose exec api python -m lumen_api.cli mark-demo
```

When the demo account has data, both commands print the rows they will delete and ask you to type its email (or pass `--yes`). They then write a `pg_dump` to `backups/` before deleting. To restore one into an empty database:

```bash
docker compose exec -T postgres createdb -U lumen lumen_restored
docker compose exec -T postgres pg_restore -U lumen -d lumen_restored < backups/<file>.dump
```

Then, signed in with **Enter demo**:

1. Settings → *Replay held-out data* → **Replay 60 days**, or **Start live feed**.
2. Review Stack: correct the predictions that are wrong.
3. Retrain: `docker compose exec api python -m lumen_api.cli retrain --wait 600`, or `POST /api/v1/admin/ml/retrain` with `X-Admin-Token`.
4. Results:
   - The **Model health** page: the decision, the gate metrics, drift and accuracy on the replayed rows ([ADR-0019](adr/ADR-0019-model-health-monitoring.md)).
   - `GET /health`: the served version.
   - `GET /api/v1/ml/model-health`: band mix, corrections, online accuracy, retrain history.
   - `GET /api/v1/demo/replay/accuracy`: online accuracy per band.
   - MLflow UI at http://localhost:5000.
5. Roll back if needed: `POST /api/v1/admin/ml/rollback` (defaults to the previous production version).

## Measured retrain with the current gate (2026-12-12)

> Not re-measured since. The figures below are from that run and that demo account.

The demo account had 43 corrections; 21 of them belong to 6 merchants that reached K=3. 12 rows trained the candidate and 9 were held out (6 distinct texts). The whole run took 62.5 s (MLflow run `36a7ff4c8c614a208a7732cf64ac74dd`, registry version 3).

| Check | Production | Candidate | Result |
|---|---|---|---|
| Held-out corrections, accuracy | 0.0 | 1.0 | Passed, p = 0.0156 |
| Global validation macro-F1 | 0.995488 | 0.995350 | **Failed**: Δ −0.000139, allowance 0.000101 |
| Largest class drop | | −0.0013 | Passed (limit −0.03) |

**Rejected.** Production stays on version 1. The global drop comes from 2 of 12,026 validation rows. [ADR-0016](adr/ADR-0016-demo-seed-safety-and-feedback-gate.md) discusses what both checks do and don't show, and measures how far the candidate generalises.

To see the **promote path**, run the fixture. It uses made-up data in a temporary registry, and its numbers say nothing about the real model:

```bash
docker compose exec trainer python -m ml.registry.gate_fixture
```

## Earlier measured run, with the previous gate (2026-12-12, Docker Compose on the development machine)

> Not re-measured since.

This run used the gate of ADR-0014, which scored only the global validation set.

Starting point: `/health` reported `source=manifest`, `model_version=v3.0`, `registry_version=1`, MLflow run `62325dce066d4241bca9bbc026826ed6`. Version 1 was bootstrapped in 49.3 s.

| Step | Time | Result |
|---|---|---|
| Reset demo account (admin) | 3.85 s | Wallets, budgets and goals reseeded. |
| Replay 60 days, stored and categorised (async batch) | 13.4 s | 312 rows, 312 hidden labels; batch 312/312. |
| Review Stack corrections | 4.1 s | 181 items in the queue, 119 of them wrong. 21 corrections sent across 6 merchants. |
| Retrain: queue → train → gate → register | 79.1 s | Task `SUCCESS`. Candidate registered as version 2 (`v20261212114602`) with the `candidate` alias. **Rejected.** |
| Replay 30 more days (earlier window, seed 43) | 1.3 s | 134 rows, scored under the served model. |

**Gate result** (MLflow run `1c17ce7cb8e14d8792f142c655e35cff`):

| Metric (validation set) | Value |
|---|---|
| Candidate macro-F1 | 0.995488 |
| Production macro-F1 | 0.995488 |
| Δ macro-F1 | 0.0 |
| Bootstrap 1-SE | 0.0 |
| Smallest per-class Δ | 0.0 |
| Corrections (raw / used after the K=3 rule) | 22 / 21 |
| Sealed final-test macro-F1 (report only, never gated) | 0.989999 |

The reason recorded was "val macro-F1 gain not above bootstrap noise". `production` stayed on version 1, the manifest was not rewritten, and `/health` still reported `v3.0` / `1`.

Why the gate rejected it: the corrected merchants (Licious, Saravana Bhavan) come from the held-out split, so they never appear in the validation set. The candidate's validation predictions were identical to production's. That gate could only promote a gain it could measure on validation, so it could never promote improvements on new merchants. The current gate adds held-out corrections for this reason.

**Online accuracy against the hidden labels** (first prediction per row, model v3.0):

| Band | After 60 days: rows | Accuracy | After both replays: rows | Accuracy |
|---|---|---|---|---|
| auto_apply | 131 | 77.9% | 188 | 75.5% |
| review | 89 | 69.7% | 129 | 68.2% |
| suggest_only | 92 | 0.0% | 129 | 0.8% |

On these unseen merchants, the *suggest-only* band is almost always wrong: the model labels `ACH/DR` and `UPI` narrations *Bills & Utilities*. Auto-applied predictions are right about 3 times in 4, far below the 0.98 auto-apply precision the thresholds were tuned to on the validation set.

Model Health after the corrections: band mix 131 / 89 / 92, correction rate 0.067, and 6 merchants eligible at K=3. The retrain history shows `bootstrap` (version 1, promoted) followed by `retrain` (version 2, rejected).

### MLflow screenshots

| | |
|---|---|
| ![Runs](screenshots/mlflow/01-experiment-runs.png) | ![Retrain run, rejected](screenshots/mlflow/02-retrain-run-rejected.png) |
| ![Bootstrap run](screenshots/mlflow/03-bootstrap-run-production.png) | ![Registered model and aliases](screenshots/mlflow/04-registered-model-aliases.png) |
| ![Version 2, candidate](screenshots/mlflow/05-version-2-candidate.png) | ![Retrain artifacts](screenshots/mlflow/06-retrain-run-artifacts.png) |
