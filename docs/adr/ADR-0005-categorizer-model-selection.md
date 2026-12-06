# ADR-0005: Transaction Categorizer Model Selection (Frugal Decision)

- **Status**: Accepted
- **Date**: 2026-12-05
- **Phase**: Phase 5 — Transaction Categorizer

## Context
We evaluated three model families on the sealed clean `final_test.parquet` (`18,338` rows), `india_like` (`1,855` rows), `simulator` (`10,000` rows), and `merchant_heldout` (`2,228` rows, 18 unseen merchants):
- **Model A**: TF-IDF (char 2–5 + word 1–2) + `LinearSVC` (unweighted, isotonic-calibrated) + deterministic merchant rules layer.
- **Model B**: `sentence-transformers/all-MiniLM-L6-v2` (`max_seq_length=32`) + `LogisticRegression` / `LinearSVC`.
- **Model B+**: Concatenated TF-IDF + `all-MiniLM-L6-v2` embeddings + `LogisticRegression` / `LinearSVC`.

## Selection Rule
Choose the **smallest model within the 95% confidence interval of the best model on `india_like` and `merchant_heldout`**, provided it meets `Macro-F1 >= 0.90` on the full test set.

## Decision
Select **Model A (`TF-IDF + LinearSVC`, unweighted, isotonic-calibrated)**.

## Evidence & Trade-offs
| Model | Full Test Macro-F1 | `india_like` Macro-F1 (95% CI) | `merchant_heldout` Macro-F1 | Lat b=1 (ms) | Size (MB) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **A: TF-IDF + LinearSVC** | **0.9483** | 0.8406 (0.820–0.861) | **0.8626** | **3.42** | **11.74** |
| B: MiniLM-L6-v2 + LinearSVC | 0.9148 | 0.8209 (0.796–0.842) | 0.6746 | 102.14 | 3.10 (+90MB) |
| B+: TF-IDF + MiniLM + LR | 0.8993 | **0.8412** (0.820–0.861) | 0.7322 | 232.87 | 13.72 (+90MB) |
| B+: TF-IDF + MiniLM + LinearSVC | 0.9410 | 0.8408 (0.820–0.862) | 0.7696 | 89.10 | 13.72 (+90MB) |

- On `india_like`, Model A (`0.8406`) is statistically indistinguishable from the highest score (`B+ LR` at `0.8412`, identical CI `[0.820–0.861]`).
- On `merchant_heldout`, Model A (`0.8626`) outperforms every `MiniLM` variant by **+9.3 to +18.8 Macro-F1 points** because character 2–5 n-grams capture subword Indian merchant stems and typos better than general English sentence embeddings.
- Model A is **~8–9× smaller** (`11.74 MB` vs `~93–104 MB`) and **~26–68× faster** on single-item CPU inference (`3.42 ms` vs `89–233 ms`).
- **Model C (Fine-Tuned Transformer)** was not run because Model A already exceeds the `0.90` target (`0.9483`) and embedding-based models degraded unseen-merchant generalization.

## Consequences
- `apps/api` can load `model_a_final.joblib` (`11.74 MB`) directly on CPU with no PyTorch/HuggingFace runtime dependency.
- Future improvements should focus on expanding `lumen_simulator` merchant diversity and resolving `Food & Dining` vs `Groceries` / `Travel` vs `Transport` label conventions rather than heavier neural architectures.

## Addendum (v2 — Harmonisation & Limits of Confidence)
- **Label-convention harmonisation (`ml/config/mapping.yaml`)**: Quick-commerce (`blinkit`, `zepto`, `instamart`) standardized to `Groceries`; local rides (`ola`, `uber`, `rapido`) to `Transport`; intercity rail (`irctc`) to `Travel`; streaming (`netflix`, `spotify`, `youtube`) to `Entertainment`; multi-category marketplaces (`amazon`, `flipkart`, `apple`, `target`, `walmart`) marked `ambiguous: true` and excluded from deterministic rules.
- **Limits of confidence as a review signal**: `1 - confidence` alone achieves AUROC `0.6747` for error detection; combining confidence, `A vs B` disagreement, and `ambiguous_merchant` flags (`ml/config/categorizer_thresholds.yaml`) raises error-detection AUROC to `0.7522` and yields a `5.0%` Full Test review band (`prec=0.8950` vs `0.9922` in Auto).
- **50-Merchant Held-Out Paired Bootstrap**: On 50 unseen merchants (`10,419` rows), Model A (`0.5689`) and Model B (`0.5500`) are within noise (`diff=+0.0189`, 95% CI `[-0.0562, +0.1117]`), confirming Model A remains the frugal choice.

## Addendum (v3 — Honest Selection Rationale, Policy Without Model B & Known Limitations)
- **Honest Selection Rationale**: On the 50-merchant paired bootstrap (`merchant_heldout`), Model A (`0.569`) vs Model B (`0.550`) had difference `+0.019` (95% CI `-0.056` to `+0.112`). **Model A was chosen on size and latency at statistically equal accuracy, not because it generalises better.**
- **Policy Without Model B**: On `val`, requiring Model A + Model B agreement added **`+0.0` percentage points** of error capture (`76.2%` with B vs `76.2%` without B). Model B is therefore **removed from the production policy** (`require_ab_agreement: false`), replaced by `unseen_score_max: 0.50` + `auto_margin_min: 0.70` + `block_ambiguous_auto: true`.
- **Known Limitations**:
  - Unseen-merchant macro-F1 is ~`0.57–0.60`.
  - Confidence AUROC is ~`0.67` for error detection on full test (`0.7865` combined with `unseen_merchant_score` on held-out merchants).
  - Simulator-derived results are indicative only.
