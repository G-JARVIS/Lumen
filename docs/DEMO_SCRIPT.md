# Demo script

A recording script in 17 steps: what to click, what should happen, and what proves it. It takes about 10 minutes to show. Prepare steps 1 to 5 before recording, because they mostly wait.

**Say this at the start: all data is simulated or replayed from held-out public datasets. There is no real bank data.**

Use a throwaway stack. The script adds rows to the demo account and a version to the model registry.

## Prepare (before recording)

| # | Do | Expected | Proof |
|---|---|---|---|
| 1 | `git clone`, `cp .env.example .env`, set `JWT_SECRET_KEY` | A clone with no model files | `ls ml/artifacts/categorizer` shows no `.joblib` |
| 2 | `docker compose --profile web up --build -d` | All services run; migrations are applied | `docker compose logs migrate`; `GET /health` answers 200 with merchant rules only |
| 3 | `docker compose run --rm trainer python -m ml.registry.setup` | Data downloaded, model trained and registered, evaluation files written | The JSON summary at the end; `ml/artifacts/categorizer/evaluations/1.json` |
| 4 | Open `http://localhost:8000/health` and MLflow at `http://localhost:5000` | `source` is `manifest`; `lumen-categorizer` version 1 has the alias `production` | Both pages |
| 5 | `docker compose exec api python -m lumen_api.cli seed-demo` | Demo account with wallets, budgets and goals | The JSON summary of the command |

## Record

| # | Click | Expected | Proof |
|---|---|---|---|
| 6 | `http://localhost:5173` → **Enter demo** | The dashboard opens with the wallets; no password was typed | Dashboard |
| 7 | **Settings** → *Replay held-out data* → **Replay 60 days** | "Done: … transactions" after some seconds | The text under the button |
| 8 | **Transactions** | Each row has a category. Doubtful ones are marked for review | `GET /api/v1/ml/review-queue` |
| 9 | **Dashboard** → *Review stack*: press `N`, choose a category, **Save**; then press `Z` | The correction is saved, then taken back | The two messages; both entries in step 16 |
| 10 | **Wallets** → **Add wallet** (UPI, ₹1,000) → **Transfer** ₹500 to it → open it → **Archive** | Net worth is the same before and after the transfer | "Before and after, unchanged" in the dialog |
| 11 | **Dashboard** → *Spending forecast*: move along the chart. Then **Budgets** | A range for each day, and the chance of going over each budget | `GET /api/v1/ml/forecast?horizon=30` |
| 12 | **Insights**, then **Recurring** | Every alert gives its reason; regular payments have a next date | Both pages |
| 13 | **Model health** | Accuracy on replayed rows is far below the test result, and drift says "Drifting". Say why: every replayed merchant is new to the model | *Accuracy in use*, *Drift from the training data* |
| 14 | **Dashboard** → *Review stack*: correct 5 or more merchants, each at least 3 times to the same category | Each correction is saved | *Review stack* gets shorter |
| 15 | `docker compose exec api python -m lumen_api.cli retrain --wait 600`, with **Model health** open | A new line appears in the version list by itself: promoted or rejected, with the reason. **Both are fine: the gate decides** | *Version history*; the run in MLflow |
| 16 | **Model health** → *Audit log* | Corrections, transfer, retrain request and decision, each with time and request ID | `GET /api/v1/admin/audit`; 401 without signing in |
| 17 | `docker compose stop mlflow`, open `/health`, `docker compose start mlflow`. Then `docker compose exec api python -m lumen_api.cli reset-demo` | The app still serves the model without MLflow. The reset shows the row counts, asks for confirmation and writes a backup first | `source` is still `manifest`; the new file in `backups/` |

## Results

| Steps | Result |
|---|---|
| 1 and 2 | **Passed** on 2026-12-14 on a fresh clone: all services started, `/health` answered 200 with `rules_fallback`, the web page answered 200, migrations reached `0014_append_only_audit_log` |
| 3 to 17 | **Not run yet** as one sequence |

Steps 6 to 17 are automated in `apps/web/e2e/demo-script.spec.ts`, which has not been run yet either. It needs `E2E_API_URL`, `E2E_BASE_URL` and `E2E_COMPOSE` (the compose command of the stack):

```bash
cd apps/web && npm run e2e -- demo-script
```
