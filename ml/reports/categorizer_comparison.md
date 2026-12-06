# Categorizer Model Comparison: A vs B vs B+ (Sealed Clean `final_test.parquet`)

> **Hardware**: CPU (Intel64 Family 6 Model 154 Stepping 3, GenuineIntel) | **max_seq_length**: 32 (p99=11, >32=0.00%) | **india_like test size**: 1855 | **merchant_heldout size**: 2228

| Model | Mix | Full Test Macro-F1 (95% CI) | Weighted-F1 | Macro-F1 (no Others) | `india_like` Macro-F1 (95% CI) | `simulator` Macro-F1 | Merchant-Heldout Macro-F1 | Noisy-Sim (3%) Macro-F1 | Lat b=1 (ms) | Lat b=64 (ms) | Size (MB) | Emb Time (s) | Train Time (s) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| A: TF-IDF + LinearSVC | Unweighted | 0.9483 (0.930-0.960) | 0.9656 | 0.8841 | 0.8406 (0.820-0.861) | 0.9665 | 0.8626 | 0.7688 | 3.42 | 0.43 | 11.74 | 0.0 | 27.9 |
| A: TF-IDF + LinearSVC | Weighted (2x) | 0.9483 (0.930-0.960) | 0.9657 | 0.8841 | 0.8406 (0.820-0.861) | 0.9665 | 0.8626 | 0.7688 | 3.27 | 0.24 | 11.74 | 0.0 | 23.0 |
| B: MiniLM-L6-v2 + LR | Unweighted | 0.9059 (0.879-0.924) | 0.9502 | 0.8469 | 0.7967 (0.772-0.815) | 0.8739 | 0.6885 | 0.7062 | 68.63 | 0.97 | 3.08 (+90MB MiniLM) | 65.1 | 34.6 |
| B: MiniLM-L6-v2 + LR | Weighted (2x) | 0.8988 (0.873-0.919) | 0.9497 | 0.8429 | 0.8078 (0.786-0.830) | 0.8729 | 0.6787 | 0.7064 | 83.90 | 1.06 | 3.08 (+90MB MiniLM) | 65.1 | 20.3 |
| B: MiniLM-L6-v2 + LinearSVC | Unweighted | 0.9148 (0.890-0.933) | 0.9570 | 0.8537 | 0.8209 (0.796-0.842) | 0.8716 | 0.6746 | 0.7049 | 102.14 | 1.07 | 3.10 (+90MB MiniLM) | 65.1 | 219.2 |
| B: MiniLM-L6-v2 + LinearSVC | Weighted (2x) | 0.9083 (0.884-0.926) | 0.9549 | 0.8470 | 0.8329 (0.811-0.854) | 0.8474 | 0.6214 | 0.6917 | 206.05 | 1.23 | 3.10 (+90MB MiniLM) | 65.1 | 327.3 |
| B+: TF-IDF + MiniLM + LR | Unweighted | 0.8993 (0.878-0.916) | 0.9658 | 0.8414 | 0.8412 (0.820-0.861) | 0.8917 | 0.7322 | 0.7180 | 232.87 | 2.12 | 13.72 (+90MB MiniLM) | 65.1 | 49.2 |
| B+: TF-IDF + MiniLM + LinearSVC | Unweighted | 0.9410 (0.923-0.953) | 0.9651 | 0.8814 | 0.8408 (0.820-0.862) | 0.9666 | 0.7696 | 0.7701 | 89.10 | 0.94 | 13.72 (+90MB MiniLM) | 65.1 | 32.1 |

## Decision-Level Calibration — Best Model: `B+: TF-IDF + MiniLM + LinearSVC [Unweighted]`

### Full Test — Bands: Auto (`>=0.85`): 99.0% | Review (`0.60-0.85`): 0.4% | Suggest (`<0.60`): 0.5%

| Threshold | Coverage (%) | Accuracy (>=thr) | Non-Others Precision (>=thr) |
| :---: | :---: | :---: | :---: |
| 0.50 | 100.0% | 0.9653 | 0.9602 |
| 0.60 | 99.5% | 0.9682 | 0.9633 |
| 0.70 | 99.2% | 0.9699 | 0.9639 |
| 0.80 | 99.1% | 0.9703 | 0.9642 |
| 0.85 | 99.0% | 0.9703 | 0.9642 |
| 0.90 | 99.0% | 0.9706 | 0.9644 |
| 0.95 | 98.9% | 0.9706 | 0.9644 |

### india_like (n=1855) — Bands: Auto (`>=0.85`): 99.3% | Review (`0.60-0.85`): 0.4% | Suggest (`<0.60`): 0.3%

| Threshold | Coverage (%) | Accuracy (>=thr) | Non-Others Precision (>=thr) |
| :---: | :---: | :---: | :---: |
| 0.50 | 100.0% | 0.9741 | 0.9680 |
| 0.60 | 99.7% | 0.9757 | 0.9706 |
| 0.70 | 99.5% | 0.9767 | 0.9705 |
| 0.80 | 99.4% | 0.9767 | 0.9704 |
| 0.85 | 99.3% | 0.9767 | 0.9704 |
| 0.90 | 99.2% | 0.9766 | 0.9703 |
| 0.95 | 99.2% | 0.9766 | 0.9703 |

### simulator (n=10000) — Bands: Auto (`>=0.85`): 99.7% | Review (`0.60-0.85`): 0.1% | Suggest (`<0.60`): 0.2%

| Threshold | Coverage (%) | Accuracy (>=thr) | Non-Others Precision (>=thr) |
| :---: | :---: | :---: | :---: |
| 0.50 | 100.0% | 0.9604 | 0.9604 |
| 0.60 | 99.8% | 0.9623 | 0.9623 |
| 0.70 | 99.8% | 0.9623 | 0.9623 |
| 0.80 | 99.7% | 0.9623 | 0.9623 |
| 0.85 | 99.7% | 0.9623 | 0.9623 |
| 0.90 | 99.7% | 0.9623 | 0.9623 |
| 0.95 | 99.5% | 0.9622 | 0.9622 |

### merchant_heldout (n=2228) — Bands: Auto (`>=0.85`): 99.3% | Review (`0.60-0.85`): 0.1% | Suggest (`<0.60`): 0.6%

| Threshold | Coverage (%) | Accuracy (>=thr) | Non-Others Precision (>=thr) |
| :---: | :---: | :---: | :---: |
| 0.50 | 100.0% | 0.9883 | 0.9883 |
| 0.60 | 99.4% | 0.9941 | 0.9941 |
| 0.70 | 99.4% | 0.9941 | 0.9941 |
| 0.80 | 99.4% | 0.9941 | 0.9941 |
| 0.85 | 99.3% | 0.9941 | 0.9941 |
| 0.90 | 99.3% | 0.9941 | 0.9941 |
| 0.95 | 98.9% | 0.9941 | 0.9941 |

## Cluster Bootstrap 95% CIs (Selected Model A: `TF-IDF + LinearSVC`, Unweighted, Isotonic-Calibrated)

| Split | Rows (`n`) | Unique Clusters | Macro-F1 | Cluster 95% CI |
| :--- | :---: | :---: | :---: | :---: |
| Full Test (`final_test`) | 18,338 | 8,537 (unique norm texts) | 0.9483 | 0.8919 – 0.9660 |
| `india_like` | 1,855 | 1,855 (unique norm texts) | 0.8406 | 0.8201 – 0.8589 |
| `simulator` | 10,000 | 209 (unique norm texts) | 0.9665 | 0.8836 – 0.9888 |
| `merchant_heldout` | 2,228 | 18 (unique merchants) | 0.8626 | 0.6786 – 1.0000 |

## Shift Calibration (`india_like`)
- `india_like` ECE: `0.5558` (raw) → `0.0119` (val-calibrated) vs. `0.0474` (`simulator`); `5x india_like` calibration mix yielded `0.0127`.
- Reliability curve: [reliability_curve_india_like.png](file:///C:/Users/Gandharva/Desktop/Lumen/ml/reports/figures/reliability_curve_india_like.png)
