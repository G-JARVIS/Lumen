# Recurring Payment Detection Evaluation (**Synthetic Only**)

> **Note**: `ml/data/raw/moneydata/` is not present; real-data validation is deferred. Results below are **synthetic only** across 30 simulated users with noisy dates, merchant aliases (`NETFLIX.COM`/`NETFLIX INDIA`/`NFLX`), price hikes, missed months, variable utility bills, yearly 2-occurrence subscriptions, and daily coffee-shop distractors.

| Benchmark | Precision | Recall | Next-Date MAE (Days) |
| :--- | :---: | :---: | :---: |
| Simulated Subscriptions (30 users, Synthetic Only) | 100.0% | 100.0% | 0.00 |
| MoneyData (Real) | N/A | N/A | N/A (deferred) |

## Recurring + Anomaly Integration Examples
- **Rent suppressed**: `rent` ₹18,000 on expected cycle → `suppressed=True`
- **Subscription price hike flagged**: `netflix` ₹499 → ₹999 → `suppressed=False`, reason=`Recurring netflix amount changed (₹999 vs usual ₹499)`, `z_flagged=False`
