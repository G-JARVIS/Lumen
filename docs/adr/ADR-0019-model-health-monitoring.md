# ADR-0019: Model Health: Exported Evaluations, Drift, Replay Accuracy and Who May See Them

- **Status**: Accepted
- **Date**: 2026-12-13
- **Amends**: ADR-0014 (what the trainer exports beside the manifest; a scheduler in the stack)

## 1. The page reads files and the database, not MLflow

Model Health shows which models are live, how each version was judged, and whether recent transactions still look like the training data. Like the rest of the API, it must work while MLflow is down (ADR-0014), so everything comes from three places:

| Source | Written by | Holds |
|---|---|---|
| `production.manifest.json` per model | the trainer (categoriser) or an evaluation run with `--promote` (the other three) | version, metrics, thresholds version, hashes, git commit, MLflow run ID |
| `categorizer/evaluations/<registry version>.json` | the trainer, for every registered version, promoted or not | stored predictions on the validation and sealed test rows, histograms of the training data, trained date |
| PostgreSQL | the worker | active `model_versions`, drift results, live predictions, hidden replay labels |

- The evaluation files hold label indexes, confidences and counts. They hold no transaction text.
- Versions registered before these files existed get one with `python -m ml.registry.lifecycle export-evaluations`. It trains and promotes nothing.
- If writing the file fails, the registration still stands, and the page says that no predictions were exported.

**The forecaster, the anomaly detector and the recurring detector have no trained file.** Their manifests record the SHA-256 of their code, and of their config if they have one, beside the metrics of the run that measured them. The page warns if that code has changed since.

## 2. Who may read it

The endpoints are under `/api/v1/admin/models` and only read.

| Caller | Sees |
|---|---|
| Valid `X-Admin-Token` | all accounts together |
| The signed-in demo account | its own rows only |
| Any other account | 403 `MODEL_HEALTH_DEMO_ONLY` |
| No credentials | 401 |

A wrong admin token is refused even with a valid demo session. The web page always uses the demo session, so the admin token never reaches the browser.

## 3. Drift: a hand-written PSI with a limit for sampling noise

The population stability index (PSI) compares two histograms. It needs a few lines of arithmetic, so no dependency was added. Four features are compared, overall and for each confidence band: text length, amount, predicted category and confidence.

- **Thresholds.** The usual ones: 0.1 is "watch", 0.2 is "drift".
- **Sampling noise.** PSI is never zero on a small sample. With no shift at all, a 40-row window can pass 0.2. A value therefore also has to exceed what chance alone would exceed once in 100 times, taken from the chi-squared distribution and the two sample sizes. Below 30 rows no judgement is made.
- **Reference.** The 17,694 training rows that have an amount. The rest are bare merchant names, which no live transaction looks like.
- **Windows.** 30 days each, ending on the last 12 Sundays and today. The demo account has about five transactions a day, so a shorter window would be mostly noise.
- **Status.** A model is "Drifting" when any feature drifts over all bands in the newest window. Drift within a single band is shown but does not change the status.

Only the first prediction for each transaction counts, so corrections and re-categorisation do not change past points.

## 4. A `beat` service schedules the check

A new Compose service, `beat`, sends the monitoring task every 15 minutes (`MODEL_MONITOR_INTERVAL_SECONDS`). The worker also runs it when it starts and after each import that categorised rows, so a replay shows up within seconds. A run replaces the points it covers, so repeating it is safe.

The results are in a new table, `ml_drift_snapshots` (migration 0013), one set per demo account and one for all accounts together. One worker can also run the beat schedule itself, but a second worker would then send every task twice.

## 5. Accuracy comes from replayed rows only

A real transaction has no known true category. Replayed rows do (ADR-0014), so accuracy is computed from them alone, and the API and the page both label it **"Replayed demo data"**. It is given per confidence band in 14-day periods, with a 95% interval, because some periods hold only a few rows. The review-band error rate is the share of wrong suggestions among those sent to review.

Corrections made by the user are not used as labels. People mostly correct wrong suggestions, so accuracy measured on them would be far too low.

## 6. Calibration on two sets of rows

The reliability curve and the expected calibration error (ECE) are computed from the stored predictions of any registered version. The confidences were fitted on the validation rows, so the ECE there flatters the model. The page shows the sealed test rows first and says this about the validation rows.

## 7. Small charts, one colour each

No three colours from the existing design tokens could be told apart reliably by colour-blind readers, and amber is reserved for warnings. So bands and features each get their own small chart in one colour instead of sharing one. Drift uses a logarithmic scale, which keeps the limit line at the same height in every chart. Each chart has a text summary, a table view and keyboard access.

## Consequences

- **The demo account is always "Drifting", and that is correct.** The replay takes amounts from the simulator and keeps only merchants missing from training, so it does not look like the training data. In the measured replay, PSI was 1.71 for amount and 2.74 for confidence, against a limit of 0.2.
- Right after a promotion, the new version has no predictions. Its drift and confidence charts stay empty, with the reason, until it categorises something.
- Only the categoriser has drift, confidence, calibration and accuracy, because only it stores a prediction for every transaction. The other three show "Not monitored".
- Drift says that the input changed, not that the model got worse. Nothing is retrained or rolled back because of it.
- **The gate can decide the same corrections both ways.** Two replays with the same 19 corrections gave one promotion and one rejection. Transaction IDs decide which corrections are held out (ADR-0016) and are new in every replay, and the global check was decided by 0.000006 of macro-F1. The page now makes this visible. The gate itself was not changed.
- Run exactly one `beat`. Two would send every task twice, which is harmless but wasteful.
- The evaluation files are not in Git, like the models. A fresh clone shows the categoriser as unavailable until one is trained and registered.
