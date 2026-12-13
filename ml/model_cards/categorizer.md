# Model Card: Lumen Transaction Categorizer (Model A)

## At a glance

<!-- The Model Health page shows these four lists as they are written here. -->

### Intended use
- Suggest one of 14 spending categories from the text of a transaction.
- Apply the category by itself only when confidence is high; ask the user to review everything else.
- Not for credit, tax or accounting decisions.

### Limitations
- Weak on merchants it has never seen: macro-F1 0.599 (95% interval 0.435 to 0.656) on 50 simulated unseen merchants, where 85.0% of the automatically applied labels were right.
- It reads only the text. Amount is not used, and the direction (money in or out) only rules labels out afterwards.
- Confidence was calibrated on rows with mostly known merchants, so it is too high on unfamiliar ones.
- About half of the training labels are Others.

### Data sources
- Training: 55,431 rows. 37,737 from the public mitulshah/transaction-categorization set, 17,206 from Lumen's own simulator and 488 from the public ARUNAGIRINATHAN/Transaction_Dataset.
- Validation: 12,026 rows, also used to calibrate confidence. Sealed test: 15,710 rows, never used for fitting.
- Version v3.0 was trained without any user's transactions. A retrain adds the corrections users make.

### What is simulated
- 17,206 of the training rows and 7,372 of the sealed test rows come from the simulator.
- The 50 unseen merchants of the hardest test are simulated.
- Replayed demo data uses held-out dataset text and labels, with simulated dates, amounts and wallets.

## Model Details (first version, kept for the record)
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

## Version 3.1 Update (Phase 9b): direction-aware inference
- **What changed:** inference only. The artifact (`model_a_v3.joblib`) is unchanged and was not retrained.
- **Allowed labels by direction:** the transaction's direction (credit or debit, from the API's income/expense type) now restricts the label set.
  - Credits: `Income`, `Transfers`, `Investments`, `Others`.
  - Debits: every label except `Income`.
- **How the restriction works** (`ml/models/categorizer/direction.py`):
  - Calibrated probabilities are cut to the allowed labels and renormalised.
  - If calibration left no mass on any allowed label, the probabilities are spread evenly and labelled `Others` at low confidence, so the review policy never applies them.
- **Rules layer:**
  - Credit-only rules map salary/payroll/stipend and interest/dividend narrations to `Income`.
  - A merchant rule whose label the direction rules out (for example a Swiggy refund credit) counts as unmatched.
  - No refund/cashback rule: the training data labels refunds and cashback `Income`. A refund rule mapping them to `Others` made 73 test rows wrong and was removed.
- **Review policy** (`categorizer_thresholds.yaml` v3.1, `block_direction_conflict_auto: true`): when the model's unrestricted top label is ruled out by the direction (a *direction conflict*), the prediction is never auto-applied.
- **Before/after evaluation** (`ml/reports/categorizer_direction_eval.md`, `python -m ml.models.categorizer.eval_direction`):

  | Set | Accuracy | Macro-F1 | ECE | Credits labelled as spending |
  |---|---|---|---|---|
  | Persona stream with true direction, before | 0.7615 | 0.5239 | 0.1854 | 27/150 |
  | Persona stream with true direction, after | 0.7698 | 0.5644 | 0.1765 | 0/150 |
  | `final_test` india_like, before | 0.9946 | — | 0.0039 | — |
  | `final_test` india_like, after (gold-label direction) | 0.9947–0.9953 | — | 0.0040 | — |
  | `val` calibration, before | — | — | 0.0016 | — |
  | `val` calibration, after (gold-label direction) | — | — | 0.0017–0.0023 | — |

  - The persona stream is 30 fresh simulated users × 90 days, 11,666 rows.
  - The persona stream has 168 direction conflicts. Auto-apply share is unchanged at 91.0%, and its precision goes from 0.8121 to 0.8212.
  - On the frozen and validation sets no row gets worse; 10–25 rows per set get better.
  - The frozen and validation sets do **not** record direction, so their "after" numbers take direction from the gold label (an upper bound). Transfers/Investments/Others rows are scored both as debits and as credits.

### Known limitation: text-only model
The model reads only the narration, so it cannot tell a salary credit from a debit that mentions "salary". Direction is applied at inference as a restriction, not learned. **At the next retrain, direction should become a training feature**. That needs datasets that record it: none of the current training, validation or test sources do. The refund/cashback convention (labelled `Income` today) should be revisited at the same time.

## Retraining from user corrections (Phase 9e)
The served model is still v3.0 (registry version 1). No retrained version has been promoted.

- **What corrections do without a retrain.** A per-user override fixes the corrected merchant immediately, for later transactions with the same normalised name. In single-tenant mode that already covers every merchant the user has corrected.
- **What a global retrain can add.** Generalisation to *similar* merchants that no override matches, such as other spellings or branches.
- **Promotion gate** ([ADR-0016](../../docs/adr/ADR-0016-demo-seed-safety-and-feedback-gate.md)). The candidate must be significantly better on held-out corrections (one-sided exact test, p < 0.05). It must also not lose more than one bootstrap standard error of macro-F1, or 3 points in any class, on global validation. Fewer than 5 corrected merchants: "insufficient feedback".
- **Latest real run** (2026-12-12, candidate version 3): **rejected**.

  | | Production v3.0 | Candidate |
  |---|---|---|
  | Held-out corrections, 6 distinct texts (p = 0.0156) | 0.0 | 1.0 |
  | Global validation macro-F1 (Δ −0.000139, allowance 0.000101) | 0.995488 | 0.995350 |
  | Uncorrected spellings of the two corrected brands, 98 texts (report only) | 4 | 56 |
  | Other unseen merchants, 1,520 texts (report only) | 688 | 680 |
  | Sealed final-test macro-F1 (report only) | | 0.989827 |

- **Caveats.** All 6 held-out texts were also in the training part, and they come from only 2 brands, so the feedback check overstates the evidence. The report-only rows use the replay pool's hidden labels and are the better sign of generalisation, but they also cover only two brands.
