# Categorizer: direction-aware labels, before/after

Model `ml\artifacts\categorizer\model_a_v3.joblib` (unchanged artifact). Before = no direction (shipped behaviour); after = labels restricted by direction and renormalised, rules honour the direction. Accuracy | macro-F1 | ECE (10 bins) | credits predicted as an expense label.

## Persona stream (true direction)

30 fresh simulated users (seeds 9100000-9100009), 90 days each: 11666 rows, 150 credits. Text = `merchant_raw`, as the API categorises it. Template-generated: indicative only.

| | Accuracy | Macro-F1 | ECE | Credits as expense label |
|---|---|---|---|---|
| Before | 0.7615 | 0.5239 | 0.1854 | 27/150 |
| After | 0.7698 | 0.5644 | 0.1765 | 0/150 |

Review policy (thresholds v3.1; after: a direction conflict never auto-applies):

| | Direction conflicts | Auto | Auto precision | Review | Suggest |
|---|---|---|---|---|---|
| Before | 0 | 91.0% | 0.8121 | 4.6% | 4.4% |
| After | 168 | 91.0% | 0.8212 | 4.1% | 4.8% |

## Frozen and validation data (direction from the gold label: an upper bound)

Transfers / Investments / Others rows have no knowable direction; each table scores them as debits and again as credits.

| Slice | Ambiguous rows as | n | Before (acc / F1 / ECE) | After (acc / F1 / ECE) |
|---|---|---|---|---|
| final_test india_like | debit | 9227 | 0.9946 / 0.9947 / 0.0039 | 0.9947 / 0.9948 / 0.0040 |
| final_test india_like | credit | 9227 | 0.9946 / 0.9947 / 0.0039 | 0.9953 / 0.9952 / 0.0040 |
| final_test india_like (non-simulator) | debit | 1855 | 0.9962 / 0.9979 / 0.0014 | 0.9968 / 0.9982 / 0.0018 |
| final_test india_like (non-simulator) | credit | 1855 | 0.9962 / 0.9979 / 0.0014 | 0.9978 / 0.9987 / 0.0004 |
| final_test simulator | debit | 7372 | 0.9942 / 0.9939 / 0.0050 | 0.9942 / 0.9939 / 0.0050 |
| final_test simulator | credit | 7372 | 0.9942 / 0.9939 / 0.0050 | 0.9947 / 0.9944 / 0.0050 |
| val (calibration) | debit | 12026 | 0.9948 / 0.9955 / 0.0016 | 0.9962 / 0.9962 / 0.0023 |
| val (calibration) | credit | 12026 | 0.9948 / 0.9955 / 0.0016 | 0.9956 / 0.9959 / 0.0017 |
| val india_like | debit | 5604 | 0.9959 / 0.9959 / 0.0041 | 0.9961 / 0.9960 / 0.0041 |
| val india_like | credit | 5604 | 0.9959 / 0.9959 / 0.0041 | 0.9963 / 0.9961 / 0.0037 |
