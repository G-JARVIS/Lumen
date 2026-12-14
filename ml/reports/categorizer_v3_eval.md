# Categoriser v3: evaluation of the shipped artifact

Measured 2026-12-10T13:26:39+00:00 (model choice: [ADR-0005](../../docs/adr/ADR-0005-categorizer-model-selection.md)) by `python -m ml.models.categorizer.eval_v3`. Artifact `ml/artifacts/categorizer/model_a_v3.joblib` (sha256 `76bd70660dbbe1a0…`), sealed `final_test.parquet` (sha256 `e69b521ccba97aa6…`, verified against `final_test.sha256`). Nothing is retrained except Model B, which is used only for the A-vs-B comparison. Predictions are made without a direction, because the frozen data does not record one.

## Size and latency

- Artifact size: 12,341,712 bytes = 11.77 MiB (12.34 MB).
- CPU latency, `predict([text])` (batch of 1), 1000 seeded `final_test` rows after 50 warm-up calls: mean 7.91 ms, median 7.04 ms, p95 18.29 ms. 15.7% of the sample hit the rules layer. CPU: Intel64 Family 6 Model 154 Stepping 3, GenuineIntel, 16 logical CPUs.

## Accuracy and macro-F1 (cluster bootstrap, 1000 resamples, 95% percentile CI)

Clusters are unique normalised description texts; for the held-out set they are merchants.

| Slice | n | Clusters | Accuracy (95% CI) | Macro-F1 (95% CI) |
|---|---:|---:|---|---|
| final_test (full) | 15,710 | 10,938 | 0.9874 (0.9845–0.9900) | 0.9900 (0.9864–0.9926) |
| final_test india_like | 9,227 | 4,465 | 0.9946 (0.9906–0.9972) | 0.9947 (0.9905–0.9974) |
| final_test india_like (non-simulator) | 1,855 | 1,855 | 0.9962 (0.9930–0.9984) | 0.9979 (0.9961–0.9991) |
| final_test simulator | 7,372 | 2,611 | 0.9942 (0.9896–0.9974) | 0.9939 (0.9890–0.9973) |
| merchant_heldout (50 merchants) | 10,419 | 50 | 0.5842 (0.4768–0.6841) | 0.5990 (0.4353–0.6555) |

## Paired A-vs-B difference in macro-F1 (paired cluster bootstrap, 500 resamples)

A = shipped TF-IDF + LinearSVC artifact; B = MiniLM-L6-v2 + LR, retrained as in `finalize_v3` from the cached v3 embeddings.

| Slice | A macro-F1 | B macro-F1 | A − B (95% CI) |
|---|---:|---:|---|
| merchant_heldout (50 merchants) | 0.5990 | 0.5663 | +0.0327 (-0.0508 to +0.1197) |
| final_test (full) | 0.9900 | 0.9581 | +0.0318 (+0.0289 to +0.0359) |
| final_test india_like | 0.9947 | 0.9678 | +0.0268 (+0.0237 to +0.0302) |

## Review policy (thresholds v3.1, as the API assigns bands)

Auto needs confidence ≥ 0.92, margin ≥ 0.7, unseen score ≤ 0.5 and no ambiguous merchant; suggest is confidence < 0.55; everything else is review. Precision = share of the band's predictions that match the gold label. Fresh user: no overrides, no seen merchants.

| Slice | n | Auto share (precision) | Review share (precision) | Suggest share (precision) | Errors outside auto |
|---|---:|---|---|---|---|
| final_test (full) | 15,710 | 96.6% (0.9971; n=15,177) | 2.8% (0.7752; n=436) | 0.6% (0.4227; n=97) | 154/198 |
| final_test india_like | 9,227 | 97.7% (0.9963; n=9,015) | 2.1% (0.9541; n=196) | 0.2% (0.5000; n=16) | 17/50 |
| final_test india_like (non-simulator) | 1,855 | 96.5% (1.0000; n=1,791) | 3.0% (0.9455; n=55) | 0.5% (0.5556; n=9) | 7/7 |
| merchant_heldout (50 merchants) | 10,419 | 54.5% (0.8502; n=5,682) | 23.9% (0.4304; n=2,486) | 21.6% (0.0826; n=2,251) | 3481/4332 |
