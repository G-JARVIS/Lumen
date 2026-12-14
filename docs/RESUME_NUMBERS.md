# Numbers that may be quoted

Every figure that may go on a CV or into an interview, with its source. If a figure is not here, do not quote it.

**None of them comes from real bank data.** Always say the label together with the number:

| Label | Meaning |
|---|---|
| **synthetic** | Output of Lumen's own simulator |
| **held-out** | Rows the model was not trained on: part public datasets, part simulator |
| **real** | Real bank transactions. No figure has this label yet |

`python` is the ML environment, see [README, "How to reproduce results"](../README.md#how-to-reproduce-results). "Date" is the last time the figure was measured.

## Categoriser (TF-IDF + linear SVM, v3.0)

Source: [ml/reports/categorizer_v3_eval.md](../ml/reports/categorizer_v3_eval.md). Command: `python -m ml.models.categorizer.eval_v3`.

| What | Number | Label | Date |
|---|---|---|---|
| Model size | 12,341,712 bytes = 11.77 MiB | measured | 2026-12-13 |
| Time per prediction, one text, laptop CPU | median 7.04 ms, mean 7.91 ms, 95% under 18.29 ms | measured | 2026-12-10 |
| Macro-F1, Indian-style text (`india_like`) | **0.9947** (95% CI 0.9905–0.9974), 9,227 rows | held-out; 7,372 rows (80%) are synthetic | 2026-12-13 |
| The same without simulator rows | 0.9979 (95% CI 0.9961–0.9991), 1,855 rows | held-out, public datasets | 2026-12-13 |
| Macro-F1, whole sealed test | 0.9900 (95% CI 0.9864–0.9926), 15,710 rows | held-out; 47% synthetic | 2026-12-13 |
| Macro-F1, **merchants it never saw** | **0.5990** (95% CI 0.4353–0.6555), 10,419 rows, 50 merchants | held-out, synthetic | 2026-12-13 |

**Quote the last row whenever you quote one of the others.** The first three mostly measure merchants the model already knows.

### Share of right predictions per confidence band

| Band | Sealed test (held-out) | 50 unseen merchants (held-out, synthetic) | Replay in the running app (below) |
|---|---|---|---|
| Automatic | 0.9971 of 15,177 | 0.8502 of 5,682 | 78.6% of 126 |
| **Review** | **0.7752** of 436 | **0.4304** of 2,486 | 63.5% of 96 |
| Suggestion only | 0.4227 of 97 | 0.0826 of 2,251 | 0% of 93 |

On the sealed test, 96.6% of rows are applied automatically; on unseen merchants, 54.5%.

## Accuracy in the running app (replay)

| What | Number | Label | Date |
|---|---|---|---|
| All bands | **50.8%** of 315 | replayed held-out rows; about 80% of the text is synthetic, amounts and dates always are | 2026-12-13 |
| Automatic / review / suggestion only | 78.6% / 63.5% / 0% | same | 2026-12-13 |
| Wrong automatic predictions from unseen merchants | 27 of 27; the review rule stopped none | same | 2026-12-13 |

- **Source:** [docs/PHASE_STATUS.md](PHASE_STATUS.md), phases 9h and 9i. One replay: 60 days, `salaried` persona, seed 42.
- **Command:** replay 60 days in the demo, then `GET /api/v1/admin/models/categorizer/online-accuracy`. The app's default persona is a different one, so its figures differ.
- It is lower than the sealed test because **every** replayed merchant is new to the model ([explanation](ML_EVIDENCE.md#7-online-against-offline-accuracy)).

## Forecaster (LightGBM quantiles)

Source: [ml/reports/forecaster_comparison.md](../ml/reports/forecaster_comparison.md). Command: `python -m ml.models.forecaster.evaluate`. 21 test periods of 30 days on 3 simulated households.

| What | LightGBM (used) | SARIMA | Repeat last week | Label | Date |
|---|---|---|---|---|---|
| MASE (below 1 beats repeating last week) | **0.6565** | 0.6469 | 0.8871 | synthetic | 2026-12-13 |
| sMAPE | **62.34%** | 61.66% | 69.44% | synthetic | 2026-12-13 |
| Days inside the 80% range | **79.5%** | 94.6% | 84.6% | synthetic | 2026-12-13 |

Do not say "best forecast": SARIMA is slightly ahead on both point scores. LightGBM was kept for its range.

## Anomaly detection (robust z-score + duplicate + velocity rules)

Source: [ml/reports/anomaly_comparison.md](../ml/reports/anomaly_comparison.md). Command: `python -m ml.models.anomaly.evaluate` (about 17 minutes). Test users were not used for tuning.

| What | Number | Label | Date |
|---|---|---|---|
| Events found | **57.0%** (95% CI 49.2–64.4%) | synthetic | 2026-12-13 |
| False alerts per user and month | **0.40** | synthetic | 2026-12-13 |
| PR-AUC | 0.4724 (95% CI 0.4211–0.5289) | synthetic | 2026-12-13 |
| Payments at odd hours | **0 of 41 found: not reliably detected** | synthetic | 2026-12-13 |
| Large payments to new merchants | 29.2% of 24 found | synthetic | 2026-12-13 |

## Recurring payments

| What | Number | Label | Date |
|---|---|---|---|
| Precision and recall | 100.0% / 100.0% on 30 simulated users | synthetic; mostly shows that the simulated subscriptions are easy | 2026-12-13 |

Source: [ml/reports/recurring_evaluation.md](../ml/reports/recurring_evaluation.md). Command: `python -m ml.models.recurring.evaluate`.

## Tests

| Suite | Result | Command | Date |
|---|---|---|---|
| API | **285**: 274 passed on SQLite, the other 11 on PostgreSQL | `pytest` and `pytest -m postgres` in `apps/api` | 2026-12-14 |
| ML | **221** passed | `python -m pytest ml/tests` | 2026-12-14 |
| Web | **243** passed, 2 skipped | `npm test` in `apps/web` | 2026-12-14 |

749 automated tests in total. In the full ML run one test failed, because a new script was missing from a list; it passed after that one-line fix.

## Own bank data

| What | Number | Label | Date |
|---|---|---|---|
| Accuracy on my own bank statement | **not run** | real | – |

To run it, add the file described in [ml/data/own_eval/README.md](../ml/data/own_eval/README.md). The file stays on your computer and is ignored by Git.
