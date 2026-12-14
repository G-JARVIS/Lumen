# ML evidence

For each machine-learning principle: what Lumen does, the file that proves it, and the command that reproduces it. Figures were checked against the named files on 2026-12-13.

**No figure here comes from real bank data.** "Synthetic" means simulator output. "Held-out" means rows the model was not trained on: part public datasets, part simulator.

Commands run from the repository root. `python` is the ML environment (`ml/.venv`); see [README, "How to reproduce results"](../README.md#how-to-reproduce-results). Evaluation scripts write to `ml/artifacts/_scratch/` and change no committed file unless you add `--promote`.

| # | Principle | Main figure | Data |
|---|---|---|---|
| 1 | [Sealed test set, no leakage](#1-sealed-test-set-and-leakage-control) | macro-F1 0.9900 | held-out |
| 2 | [Generalisation to new merchants](#2-generalisation-to-new-merchants) | macro-F1 0.5990 | held-out, synthetic |
| 3 | [Uncertainty on every claim](#3-uncertainty-on-every-claim) | 95% intervals | – |
| 4 | [Simplest model that does the job](#4-simplest-model-that-does-the-job) | +0.0327, interval includes 0 | held-out, synthetic |
| 5 | [Calibrated confidence](#5-calibrated-confidence) | ECE 0.0039 | held-out |
| 6 | [Knowing when to ask](#6-knowing-when-to-ask) | 0.9971 of automatic labels right | held-out |
| 7 | [Online against offline accuracy](#7-online-against-offline-accuracy) | 50.8% on replayed rows | held-out text, simulated timeline |
| 8 | [Learning from corrections](#8-learning-from-corrections) | 19 corrections, rejected | replayed demo |
| 9 | [A gate before promotion](#9-a-gate-before-promotion) | p < 0.05 and no regression | replayed demo |
| 10 | [Reproducibility and lineage](#10-reproducibility-and-lineage) | hashes, seeds, Git commit | – |
| 11 | [Training and serving are separate](#11-training-and-serving-are-separate) | SHA-256 checked before loading | – |
| 12 | [Forecasts tested in time order](#12-forecasts-tested-in-time-order) | MASE 0.6565 | synthetic |
| 13 | [Honest forecast ranges](#13-honest-forecast-ranges) | 79.5% inside an 80% range | synthetic |
| 14 | [Rare events and alert fatigue](#14-rare-events-and-alert-fatigue) | 57.0% found, 0.40 false alerts | synthetic |
| 15 | [Reasons with every prediction](#15-reasons-with-every-prediction) | – | – |
| 16 | [Drift monitoring](#16-drift-monitoring) | PSI 2.47 for confidence | replayed demo |

## 1. Sealed test set and leakage control

The final test set is committed with its hash and was never used for fitting or tuning. Duplicates are removed before splitting. A replayed row is used only if neither its text nor its merchant is in any training file.

- **Figure:** macro-F1 0.9900 (95% CI 0.9864–0.9926) on 15,710 rows. 7,372 of them are simulated.
- **Proof:** [categorizer_v3_eval.md](../ml/reports/categorizer_v3_eval.md), [final_test.sha256](../ml/data/frozen/final_test.sha256), [test_replay_pool.py](../ml/tests/test_replay_pool.py)
- **Reproduce:** `python -m ml.models.categorizer.eval_v3`

## 2. Generalisation to new merchants

A high test score can hide that the model only remembers merchants. So 50 simulated merchants were kept out of training entirely and are scored separately. This is the number that predicts behaviour on a new shop.

- **Figure:** macro-F1 0.5990 (95% CI 0.4353–0.6555) and accuracy 0.5842 on 10,419 rows.
- **Proof:** [categorizer_v3_eval.md](../ml/reports/categorizer_v3_eval.md), row `merchant_heldout`
- **Reproduce:** `python -m ml.models.categorizer.eval_v3`

## 3. Uncertainty on every claim

Rows that share a text or a merchant are not independent, so the bootstrap resamples those groups instead of single rows. Event counts get Wilson intervals. Small samples therefore show wide intervals instead of false precision.

- **Figure:** 0.4353–0.6555 for 50 merchants, against 0.9864–0.9926 for 10,938 distinct texts.
- **Proof:** [categorizer_v3_eval.md](../ml/reports/categorizer_v3_eval.md), [anomaly_comparison.md](../ml/reports/anomaly_comparison.md)
- **Reproduce:** `python -m ml.models.categorizer.eval_v3`, `python -m ml.models.anomaly.evaluate`

## 4. Simplest model that does the job

TF-IDF with a linear SVM was compared with a sentence-embedding model (MiniLM). On unseen merchants the difference of +0.0327 could be zero (95% CI −0.0508 to +0.1197). The SVM was kept because it is small and fast, not because it generalises better.

- **Figure:** 11.77 MiB and a median of 7.04 ms per prediction on a laptop CPU.
- **Proof:** [categorizer_v3_eval.md](../ml/reports/categorizer_v3_eval.md), [categorizer model card](../ml/model_cards/categorizer.md)
- **Reproduce:** `python -m ml.models.categorizer.eval_v3`

## 5. Calibrated confidence

The raw SVM score is turned into a probability with isotonic regression on validation rows. The expected calibration error (ECE) then tells how far "90% sure" is from being right 90% of the time. Calibration holds only for familiar data: on a simulated stream of everyday spending the error is much larger.

- **Figure:** ECE 0.0039 on Indian-style test rows and 0.1765 on the simulated stream.
- **Proof:** [categorizer_direction_eval.md](../ml/reports/categorizer_direction_eval.md)
- **Reproduce:** `python -m ml.models.categorizer.eval_direction`

## 6. Knowing when to ask

A prediction is applied automatically only if confidence and margin are high, the merchant's words are mostly known, and the merchant is not ambiguous. Everything else goes to review or is only suggested. The thresholds were chosen on validation rows and have not been changed since.

- **Figure:** 96.6% of sealed test rows are applied automatically, and 0.9971 of those are right. On unseen merchants it is 54.5%, and 0.8502 are right.
- **Proof:** [categorizer_v3_eval.md](../ml/reports/categorizer_v3_eval.md), section "Review policy"; [categorizer_thresholds.yaml](../ml/config/categorizer_thresholds.yaml)
- **Reproduce:** `python -m ml.models.categorizer.eval_v3`

## 7. Online against offline accuracy

The demo replays held-out rows through the running app and compares each first prediction with a hidden label. It gets far fewer right than the offline test:

| Band | Replay, 60 days (`salaried` persona, seed 42) | Sealed test | 50 unseen merchants, offline |
|---|---|---|---|
| High (applied automatically) | 78.6% of 126 | 99.7% | 85.0% |
| Medium (sent to review) | 63.5% of 96 | 77.5% | 43.0% |
| Low (suggestion only) | 0% of 93 | 42.3% | 8.3% |
| All | **50.8% of 315** | 98.7% | 58.4% |

**Why the gap: every replayed merchant is new to the model.** The sealed test consists mostly of merchants it was trained on. The fair offline comparison is the last column, and there the replay is in the expected range. The replay is also small and repeats a few merchants, so one misread merchant moves the figure a lot.

**All 27 wrong High predictions came from unseen merchants, and the rule meant to stop them fired for none of them.** The rule sends a prediction to review when *more than* half of the merchant's words are unknown. Most of these errors are misspellings such as "LICIOUS FRESH", where exactly one word in two is known ("fresh"). The score is then exactly 0.50, just under the limit. With the default persona it is the same: 21 wrong High predictions, all unseen, none stopped.

The rule does work elsewhere: it fired for 82 of the 96 Medium rows and 92 of the 93 Low rows. The limit was not changed, because tuning it on replay rows would use up the test data.

- **Proof:** [PHASE_STATUS.md](PHASE_STATUS.md), phases 9h and 9i; [categorizer_v3_eval.md](../ml/reports/categorizer_v3_eval.md); the Model Health page, "Accuracy in use"
- **Reproduce:** replay 60 days in the demo, then `GET /api/v1/admin/models/categorizer/online-accuracy`. The default persona differs from the one in the table.

## 8. Learning from corrections

A correction takes effect at once as a rule for that user and merchant. The shared model learns from it only in a separate retrain, and only when a merchant was corrected at least 3 times to the same category, for at least 5 merchants. One odd click therefore cannot change the model for everyone.

- **Figure:** in the repeated case, 19 corrections from 6 merchants qualified; 12 trained the candidate and 7 tested it.
- **Proof:** [feedback_rule.py](../ml/models/categorizer/feedback_rule.py), [test_retrain_gate.py](../ml/tests/test_retrain_gate.py), [ADR-0020](adr/ADR-0020-audit-log-stable-gate-and-fresh-clone.md)
- **Reproduce:** `python -m pytest ml/tests/test_retrain_gate.py`

## 9. A gate before promotion

A retrained model replaces the live one only if it is significantly better on held-out corrections (exact test, p < 0.05) **and** did not get worse on the general validation set. The same corrections always give the same decision. Every decision is recorded, including rejections.

- **Figure:** p = 0.015625 passed, but macro-F1 fell by 0.000080 with 0.000058 allowed: **rejected**, twice in a row.
- **Proof:** [retrain.py](../ml/models/categorizer/retrain.py), [ADR-0016](adr/ADR-0016-demo-seed-safety-and-feedback-gate.md), [ADR-0020](adr/ADR-0020-audit-log-stable-gate-and-fresh-clone.md)
- **Reproduce:** `docker compose exec trainer python -m ml.registry.gate_fixture` (made-up data that takes the promotion path)

## 10. Reproducibility and lineage

Runs are seeded and logged to MLflow with parameters, metrics, input-file hashes and the Git commit. Anomaly detection was run again on 2026-12-13 and gave a byte-identical report. Training the categoriser again gives nearly the same scores, not the same file.

- **Proof:** [tracking.py](../ml/tracking.py), [test_tracking.py](../ml/tests/test_tracking.py), [anomaly manifest](../ml/artifacts/anomaly/production.manifest.json)
- **Reproduce:** `docker compose run --rm trainer python -m ml.registry.setup` on a fresh clone

## 11. Training and serving are separate

Training runs in its own service. The API reads an exported manifest, checks the model file's SHA-256 and refuses a file that does not match. It needs neither MLflow nor a restart, and falls back to merchant rules if there is no model.

- **Proof:** [model_manifest.py](../apps/api/src/lumen_api/services/model_manifest.py), [test_model_lifecycle.py](../apps/api/tests/test_model_lifecycle.py), [ADR-0014](adr/ADR-0014-single-tenant-demo-replay-and-model-lifecycle.md)
- **Reproduce:** `docker compose run --rm --no-deps api pytest tests/test_model_lifecycle.py`

## 12. Forecasts tested in time order

Each test period lies after the data the model was fitted on, and the start moves forward 14 days at a time. The result is compared with simply repeating last week; a MASE below 1 is better than that. A SARIMA model is slightly ahead on this score, and the report says so.

- **Figure:** sMAPE 62.34% and MASE 0.6565 for LightGBM; 61.66% and 0.6469 for SARIMA. 21 test periods, 3 simulated households.
- **Proof:** [forecaster_comparison.md](../ml/reports/forecaster_comparison.md)
- **Reproduce:** `python -m ml.models.forecaster.evaluate`

## 13. Honest forecast ranges

The app shows a range, not just a number. The range is adjusted on recent days (conformal calibration), so that about 80% of days should fall inside. That is why LightGBM was chosen over SARIMA, whose range is far too wide.

- **Figure:** 79.5% of days inside for LightGBM and 94.6% for SARIMA, with a target of 80.0%.
- **Proof:** [forecaster_comparison.md](../ml/reports/forecaster_comparison.md), [forecaster model card](../ml/model_cards/forecaster.md)
- **Reproduce:** `python -m ml.models.forecaster.evaluate`

## 14. Rare events and alert fatigue

Only 2.19% of the simulated rows are anomalies, so accuracy would say nothing. The report uses PR-AUC, the share of events found, and false alerts per user and month. It also names what does not work.

- **Figure:** 57.0% of events found (95% CI 49.2–64.4%) with 0.40 false alerts per user and month. **Payments at odd hours are not reliably detected: 0 of 41** (0–9%). Large payments to new merchants: 29.2%.
- **Proof:** [anomaly_comparison.md](../ml/reports/anomaly_comparison.md), [ADR-0008](adr/ADR-0008-anomaly-and-recurring-detection.md)
- **Reproduce:** `python -m ml.models.anomaly.evaluate` (took 17 minutes here)

## 15. Reasons with every prediction

The categoriser names the words that decided the category, and every alert says why it was raised, such as "13.1x your usual rapido spend". A person can check a reason; a bare score they cannot.

- **Proof:** [tfidf_model.py](../ml/models/categorizer/tfidf_model.py), [anomaly_comparison.md](../ml/reports/anomaly_comparison.md), section 5
- **Reproduce:** `python -m ml.models.anomaly.evaluate`

## 16. Drift monitoring

Recent transactions are compared with household spending at the merchants the model was trained on, using the population stability index (PSI) with a limit for sampling noise. In the demo an alert is expected, because the replay uses only unseen merchants. It means that the data is different, not that the model got worse.

- **Figure:** PSI 2.47 for confidence and 1.04 for category, but 0.07 for amount, with a limit of 0.2. The same replay with known merchants raises no alert (highest: 0.17).
- **Proof:** [model_monitoring.py](../apps/api/src/lumen_api/domain/model_monitoring.py), [evaluation_export.py](../ml/registry/evaluation_export.py), [ADR-0020](adr/ADR-0020-audit-log-stable-gate-and-fresh-clone.md)
- **Reproduce:** replay 60 days in the demo, then `GET /api/v1/admin/models/categorizer/drift`

## Not proven

| Claim | Status |
|---|---|
| Accuracy on a real bank statement | **Not run.** The tool exists: [ml/data/own_eval](../ml/data/own_eval/README.md) |
| Forecast, anomaly and recurring detection on real data | Not measured; synthetic evidence only |
| Any effect on real users | Not measured; Lumen has no users |
| Recurring payments | 100.0% precision and recall on 30 simulated users, which mostly shows that the simulated subscriptions are easy ([report](../ml/reports/recurring_evaluation.md)) |
