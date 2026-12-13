# Model Card: Lumen Recurring Payment Detector (**Algorithmic, Synthetic Eval Only**)

## At a glance

<!-- The Model Health page shows these four lists as they are written here. -->

### Intended use
- Find subscriptions, rent and bills that repeat weekly, monthly, quarterly or yearly, and estimate the next date.
- Keep expected payments out of the anomaly alerts, and flag a changed price.

### Limitations
- Needs 3 payments to the same merchant (2 for yearly ones).
- Can miss payments that repeat every two months, or yearly ones that move by more than 15 days.
- Never checked against real labelled accounts.

### Data sources
- No training data: rules on the dates and amounts of the user's own payments.
- Thresholds are in ml/config/recurring_thresholds.yaml.

### What is simulated
- Everything in the evaluation: 30 simulated users with 6 repeating payments each.
- The 100% precision and recall were measured on patterns written alongside the rules, so expect less on real accounts.

## Method

- **Method**: Deterministic + statistical regularity algorithm (`RecurringDetector`), **not deep learning**.
- **Config Version**: `ml/config/recurring_thresholds.yaml` v`1.0`.
- **Minimum Occurrences**: `3` for weekly/monthly/quarterly; **`2` for yearly** (with tight `<= 5%` amount CV and `±15d` interval tolerance, since 3+ years of history is rarely present).
- **Edge Cases Handled**: Merchant aliases via `extract_merchant()`, price changes (recent 3-occurrence CV), missed/late months (`2x` gap tolerance), variable utility bills (CV up to `35%`), and daily frequent non-recurring merchants (filtered by `median_gap >= 4.0d`).

## Evaluation (**Synthetic Only**)
- **30 simulated users**: Precision = **100.0%**, Recall = **100.0%**, Next-date MAE = **0.00 days**.
- **Known Limitations**: Real-data validation on MoneyData is deferred (`ml/data/raw/moneydata/` missing). Irregular bi-monthly or ad-hoc annual renewals with >15d drift may be missed.
