# Model Card: Lumen Transaction Categorizer (Model A)

## Model Details
- **Model**: `TfidfCategorizer` (`char_wb` 2–5 grams, max 50k features + `word` 1–2 grams, max 25k features) + `LinearSVC` (unweighted) with `isotonic` probability calibration on `val`, fronted by a deterministic `RulesCategorizer` for known merchants.
- **MLflow Registry**: `lumen-categorizer-model-a` (`ml/artifacts/categorizer/model_a_final.joblib`, `11.74 MB`).
- **Interface**: `Categorizer.predict(texts, amounts) -> list[(label, confidence, top_features)]` returning top-3 contributing n-grams (or `rule:<merchant>`).
- **Inference Latency (CPU)**: `3.42 ms/pred` (batch=1), `0.43 ms/pred` (batch=64).

## Intended Use
- Automated categorization of personal finance transaction descriptions into 14 Lumen categories (`Bills & Utilities`, `Education`, `Entertainment`, `Food & Dining`, `Groceries`, `Health`, `Income`, `Investments`, `Others`, `Rent`, `Shopping`, `Transfers`, `Transport`, `Travel`).
- Confidence-tiered UX:
  - `auto_apply`: `>= 0.98` (or `>= 0.85` standard tier)
  - `review`: `[0.50, 0.98)` (or `[0.60, 0.85)`)
  - `suggest_only`: `< 0.50` (or `< 0.60`)

## Data Sources
- **Training (`train_rebalanced.parquet`, 60,854 rows)**: `mitulshah` (cleaned global/US-style), `arunagirinathan`, `expense_tracker_002`, and `lumen_simulator` (noisy Indian UPI/POS/NEFT strings with 3% label noise in train only).
- **Validation (`val_rebalanced.parquet`, 14,362 rows)**: Used for model selection and isotonic calibration.
- **Sealed Clean Test (`ml/data/frozen/final_test.parquet`, 18,338 rows, `sha256=452861e42a8b9a31...`)**: Clean-labelled (`label_noise_rate=0.0` on simulator rows).
- **Merchant-Held-Out Test (`test_merchant_heldout.parquet`, 2,228 rows)**: 18 distinct merchants never seen during training.

## Metrics (On This Dataset — Cluster Bootstrap 95% CIs)
| Split | Rows (`n`) | Unique Clusters | Macro-F1 | Cluster 95% CI | ECE (After Cal) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Full Test (`final_test`) | 18,338 | 8,537 (unique norm texts) | 0.9483 | 0.8919 – 0.9660 | — |
| `india_like` | 1,855 | 1,855 (unique norm texts) | 0.8406 | 0.8201 – 0.8589 | 0.0119 |
| `simulator` | 10,000 | 209 (unique norm texts) | 0.9665 | 0.8836 – 0.9888 | 0.0474 |
| `merchant_heldout` | 2,228 | 18 (unique merchants) | 0.8626 | 0.6786 – 1.0000 | — |

## Limitations & Simulator-vs-Real Caveat
- **Do not claim real-world accuracy**: `mitulshah` is cleaner than real-world Indian bank/UPI text, and `lumen_simulator` is template-generated (`209` unique normalized strings across `10,000` test rows). A single blended score is misleading; `india_like` (`0.8406`) and `merchant_heldout` (`0.8626`) are the honest indicators of generalization.
- **Sharp isotonic probabilities**: `LinearSVC` + isotonic calibration pushes `98.77%` of predictions to `>= 0.98`, leaving only `1.22%` in the review band.

## Known Failure Modes (from `val` `india_like` error analysis)
1. **Quick-commerce ambiguity**: `Blinkit` is labeled `Food & Dining` in some `india_like` rows vs. `Groceries` in `lumen_simulator` / rules.
2. **Travel vs. Transport**: `IRCTC Ticket` and `Ola Cab` are sometimes labeled `Travel` in `india_like` while the model predicts `Transport`.
3. **Subscription vs. Others**: `Netflix - INDIA Store` / `Amazon #8305 - INDIA` labeled `Others` in `mitulshah` are predicted as `Entertainment` / `Shopping`.

## Version 2 Update (Harmonised Conventions & 168-Merchant Simulator)
- **MLflow Registry**: `lumen-categorizer-model-a` **version 2** (`ml/artifacts/categorizer/model_a_v2.joblib`).
- **Sealed Clean Test (`final_test.parquet`)**: `sha256=18b8888a4067f3bb...` (`15,710` rows, `10,890` unique normalized texts; `7,204` unique simulator texts across `168` merchants).
- **Harmonised Confusion Deltas**: `Food & Dining -> Groceries` reduced from `307` to `31`; `Entertainment <-> Shopping` reduced to `0 / 0`.
- **Error-Detection Informativeness**: `1 - confidence` AUROC `0.6747` (AUPRC `0.2278`), `1 - margin` AUROC `0.6764`, `A vs B disagreement` AUROC `0.6745`, combined signal AUROC **`0.7522`**.
- **Review Policy (`ml/config/categorizer_thresholds.yaml`)**: Full Test `Auto=94.4% (prec=0.9922)` | `Review=5.0% (prec=0.8950)` | `Suggest=0.6% (prec=0.4082)`.
- **50-Merchant Held-Out Paired Bootstrap (`merchant_heldout`, `n=10,419`)**: Model A `0.5689` vs Model B `0.5500`, paired diff `+0.0189`, 95% CI `(-0.0562, +0.1117)`. Simulator-derived results are indicative only.

## Version 3 Closeout & Known Limitations
- **MLflow Registry**: `lumen-categorizer-model-a` **version 3** (`ml/artifacts/categorizer/model_a_v3.joblib`), `require_ab_agreement: false` (Model B added `+0.0` pp error capture on `val` and is not shipped).
- **Model Selection Rationale**: On the 50-merchant paired bootstrap (`merchant_heldout`), Model A (`0.569`) vs Model B (`0.550`) differed by `+0.019` (95% CI `-0.056` to `+0.112`). **Model A was chosen on size (`11.74 MB` vs `~93 MB`) and CPU latency (`3.4 ms` vs `~69–102 ms`) at statistically equal accuracy, not because it generalises better.**
- **Threshold Hygiene**: All cutoffs in `ml/config/categorizer_thresholds.yaml` (`auto_confidence_min=0.92`, `auto_margin_min=0.70`, `unseen_score_max=0.50`, `suggest_floor=0.55`) were chosen on `val` only, then evaluated once on the new sealed `final_test.parquet` (`seed=20261206`, `sha256=e69b521ccba97aa6...`).

### Known Limitations
- Unseen-merchant macro-F1 is approximately `0.57–0.60` (`0.5689` v2 / `0.5990` v3 on 50 held-out merchants).
- Confidence alone has limited error-detection power (`AUROC ~0.67` on full test / `0.73` on held-out merchants); combining with `unseen_merchant_score` raises held-out AUROC to `0.7865`.
- **Simulator-derived results are indicative only** (`0.9900` Full Test / `0.9939` simulator Macro-F1 reflect clean template-generated distributions after label harmonisation).
