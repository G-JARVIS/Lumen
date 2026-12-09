# Model Card: Lumen Recurring Payment Detector (**Algorithmic, Synthetic Eval Only**)

- **Method**: Deterministic + statistical regularity algorithm (`RecurringDetector`), **not deep learning**.
- **Config Version**: `ml/config/recurring_thresholds.yaml` v`1.0`.
- **Minimum Occurrences**: `3` for weekly/monthly/quarterly; **`2` for yearly** (with tight `<= 5%` amount CV and `±15d` interval tolerance, since 3+ years of history is rarely present).
- **Edge Cases Handled**: Merchant aliases via `extract_merchant()`, price changes (recent 3-occurrence CV), missed/late months (`2x` gap tolerance), variable utility bills (CV up to `35%`), and daily frequent non-recurring merchants (filtered by `median_gap >= 4.0d`).

## Evaluation (**Synthetic Only**)
- **30 simulated users**: Precision = **100.0%**, Recall = **100.0%**, Next-date MAE = **0.00 days**.
- **Known Limitations**: Real-data validation on MoneyData is deferred (`ml/data/raw/moneydata/` missing). Irregular bi-monthly or ad-hoc annual renewals with >15d drift may be missed.
