# Numbers that may be quoted

If a figure is not here, do not quote it. **None comes from real bank data.** Say the label with the number: **synthetic** = output of Lumen's simulator; **held-out** = rows the model was not trained on, part public datasets, part simulator; **real** = real bank transactions.

Commands run from the repository root with the ML environment ([setup](../README.md#how-to-reproduce-results)).

| What | Number | Label | Source and command | Measured |
|---|---|---|---|---|
| Categoriser size | 12.3 MB (12,341,712 bytes) | – | [categorizer_v3_eval.md](../ml/reports/categorizer_v3_eval.md), `eval_v3` | 2026-12-14 |
| Time per prediction, laptop CPU | median 11.5 ms, 95% under 22.2 ms, with the app running | held-out | 1,000 single predictions, the method of `eval_v3` | 2026-12-14 |
| The same, earlier report | median 7.0 ms, 95% under 18.3 ms | held-out | categorizer_v3_eval.md, `eval_v3` | 2026-12-10 |
| Macro-F1, Indian-style text | 0.995 (0.991–0.997); mostly merchants seen in training | held-out, 80% synthetic | same | 2026-12-13 |
| **Macro-F1, unseen merchants** | **0.60** (0.44–0.66), 50 merchants | held-out, synthetic | same | 2026-12-13 |
| Offline precision, automatic band | 0.997; on unseen merchants 0.850 | held-out | same | 2026-12-13 |
| Offline precision, review band | 0.775; on unseen merchants 0.430 | held-out | same | 2026-12-13 |
| **Accuracy in the app, all bands** | **53%** (359 of 678) | held-out text, about 80% synthetic; amounts and dates synthetic | Model health page after several replays; changes with each replay | 2026-12-14 |
| Automatic / review / suggestion only | 73% of 343 / 69% of 156 / 1% of 179 | same | same | 2026-12-14 |
| Forecaster MASE | 0.66; 28-day average 0.69, SARIMA 0.65 | synthetic | [forecaster_comparison.md](../ml/reports/forecaster_comparison.md), `python -m ml.models.forecaster.evaluate` | 2026-12-13 |
| Forecaster sMAPE | 62.3%; SARIMA 61.7% | synthetic | same | 2026-12-13 |
| Days inside the 80% range | 79.5%; SARIMA 94.6% | synthetic | same | 2026-12-13 |
| Anomaly events found | 57.0% (49.2–64.4%) | synthetic | [anomaly_comparison.md](../ml/reports/anomaly_comparison.md), `python -m ml.models.anomaly.evaluate` | 2026-12-13 |
| False alerts per user and month | 0.40 | synthetic | same | 2026-12-13 |
| Odd-hour payments found | 0 of 41: not reliably detected | synthetic | same | 2026-12-13 |
| API tests | 285 passed (274 SQLite, 11 PostgreSQL) | – | `pytest` in `apps/api` | 2026-12-14 |
| ML tests | 221 passed | – | `python -m pytest ml/tests` | 2026-12-14 |
| Web tests | 243 passed, 2 skipped | – | `npm test` in `apps/web` | 2026-12-14 |
| **Accuracy on my own bank statement** | **not run** | real | [own_eval](../ml/data/own_eval/README.md) | – |

`eval_v3` stands for `python -m ml.models.categorizer.eval_v3`. Ranges in brackets are 95% intervals.

**When quoting:**
- Give the unseen-merchant figure together with any high offline score.
- Do not call the forecaster the best model: SARIMA is slightly ahead on both point scores.
