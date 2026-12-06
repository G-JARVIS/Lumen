# Lumen ML Raw Data Quality Report

Raw directory: `C:\Users\Gandharva\Desktop\Lumen\ml\data\raw`
Sources found: mitulshah, expense_tracker_002, arunagirinathan, creditcard

## Source: `mitulshah`

- **Row count**: 100,000
- **Columns**: `transaction_description`, `category`, `country`, `currency`

### Category Distribution

| Raw Category | Count | % |
| --- | ---: | ---: |
| Utilities & Services | 10,110 | 10.11% |
| Financial Services | 10,081 | 10.08% |
| Income | 10,064 | 10.06% |
| Entertainment & Recreation | 10,037 | 10.04% |
| Healthcare & Medical | 10,025 | 10.03% |
| Transportation | 10,013 | 10.01% |
| Shopping & Retail | 10,002 | 10.00% |
| Food & Dining | 9,961 | 9.96% |
| Charity & Donations | 9,857 | 9.86% |
| Government & Legal | 9,850 | 9.85% |

### Country Split

| Country | Count | % |
| --- | ---: | ---: |
| INDIA | 20,215 | 20.21% |
| CANADA | 19,976 | 19.98% |
| AUSTRALIA | 19,962 | 19.96% |
| UK | 19,925 | 19.93% |
| USA | 19,922 | 19.92% |

### Currency Split

| Currency | Count | % |
| --- | ---: | ---: |
| INR | 20,215 | 20.21% |
| CAD | 19,976 | 19.98% |
| AUD | 19,962 | 19.96% |
| GBP | 19,925 | 19.93% |
| USD | 19,922 | 19.92% |

### Description & Duplicate Stats

- **Length (chars)**: min=2, median=18.0, mean=19.0, max=61
- **Exact-duplicate rate**: 40.62%
- **Near-duplicate rate (normalised text)**: 46.32%

### 10 Random Samples

| transaction_description | category | country | currency |
| --- | --- | --- | --- |
| Big Lots | Shopping & Retail | INDIA | INR |
| CTA - AUSTRALIA TXN657521 | Transportation | AUSTRALIA | AUD |
| Cedars-Sinai | Healthcare & Medical | AUSTRALIA | AUD |
| Exxon | Transportation | INDIA | INR |
| Walk-in Clinic | Healthcare & Medical | INDIA | INR |
| Medicare | Government & Legal | AUSTRALIA | AUD |
| Costco #5243 - USA | Shopping & Retail | USA | USD |
| Credit | Income | AUSTRALIA | AUD |
| Habitat for Humanity | Charity & Donations | UK | GBP |
| Laser Tag (Mobile) | Entertainment & Recreation | CANADA | CAD |

## Source: `expense_tracker_002`

- **Row count**: 2,932
- **Columns**: `categories`, `note`, `amount`, `currency`, `type`

### Category Distribution

| Raw Category | Count | % |
| --- | ---: | ---: |
| Transportation | 620 | 21.15% |
| Food & Drink | 583 | 19.88% |
| Bills & Fees | 287 | 9.79% |
| Other | 196 | 6.68% |
| Rent | 165 | 5.63% |
| <NULL> | 161 | 5.49% |
| Utilities | 157 | 5.35% |
| Health & Fitness | 152 | 5.18% |
| Shopping | 150 | 5.12% |
| Salary | 147 | 5.01% |
| Entertainment | 143 | 4.88% |
| Investment | 142 | 4.84% |
| Apparel | 7 | 0.24% |
| Allowance | 6 | 0.20% |
| Household | 6 | 0.20% |
| Social Life | 5 | 0.17% |
| Petty Cash | 1 | 0.03% |
| Education | 1 | 0.03% |
| Gift | 1 | 0.03% |
| Beauty | 1 | 0.03% |
| Self-Development | 1 | 0.03% |

### Currency Split

| Currency | Count | % |
| --- | ---: | ---: |
| USD | 2,932 | 100.00% |

### Description & Duplicate Stats

- **Length (chars)**: min=0, median=0.0, mean=1.1, max=43
- **Exact-duplicate rate**: 94.54%
- **Near-duplicate rate (normalised text)**: 94.54%

### 10 Random Samples

| categories | note | amount | currency | type |
| --- | --- | --- | --- | --- |
| Transportation | None | 0.24 | USD | Expense |
| Rent | None | 1015.8 | USD | Expense |
| Transportation | None | 1391.44 | USD | Expense |
| Salary | None | 937.35 | USD | Expense |
| Rent | None | 771.26 | USD | Expense |
| Other | None | 1664.0 | USD | Income |
| Investment | None | 4727.0 | USD | Income |
| Food & Drink | None | 0.42 | USD | Expense |
| Food & Drink | None | 0.36 | USD | Expense |
| Food & Drink | None | 0.9 | USD | Expense |

## Source: `arunagirinathan`

- **Row count**: 1,000
- **Columns**: `date`, `description`, `amount`, `category`

### Category Distribution

| Raw Category | Count | % |
| --- | ---: | ---: |
| Income | 155 | 15.50% |
| Food | 153 | 15.30% |
| Bills | 150 | 15.00% |
| Shopping | 139 | 13.90% |
| Travel | 138 | 13.80% |
| Entertainment | 134 | 13.40% |
| Health | 131 | 13.10% |

### Description & Duplicate Stats

- **Length (chars)**: min=11, median=18.0, mean=18.6, max=27
- **Exact-duplicate rate**: 0.80%
- **Near-duplicate rate (normalised text)**: 0.80%

### 10 Random Samples

| date | description | amount | category |
| --- | --- | --- | --- |
| 2025-09-20 | Blinkit txn_327 | 1748.13 | Food |
| 2025-04-14 | Monthly Salary txn_804 | 66249.0 | Income |
| 2025-04-13 | Interest Credit txn_326 | 28221.0 | Income |
| 2025-10-06 | Apollo Pharmacy txn_464 | 925.58 | Health |
| 2025-12-31 | Nike Store txn_356 | 214.16 | Shopping |
| 2025-03-31 | Gaming Arcade txn_726 | 511.73 | Entertainment |
| 2025-09-15 | Gaming Arcade txn_791 | 313.99 | Entertainment |
| 2025-08-09 | Property Tax txn_708 | 3513.02 | Bills |
| 2025-08-13 | Jio Fiber txn_537 | 4982.02 | Bills |
| 2025-05-10 | Dividends txn_826 | 66885.0 | Income |

## Source: `creditcard`

- **Row count**: 284,807
- **Columns**: `Time`, `V1`, `V2`, `V3`, `V4`, `V5`, `V6`, `V7`, `V8`, `V9`, `V10`, `V11`, `V12`, `V13`, `V14`, `V15`, `V16`, `V17`, `V18`, `V19`, `V20`, `V21`, `V22`, `V23`, `V24`, `V25`, `V26`, `V27`, `V28`, `Amount`, `Class`

### Category Distribution

| Raw Category | Count | % |
| --- | ---: | ---: |
| 0 | 284,315 | 99.83% |
| 1 | 492 | 0.17% |

### 10 Random Samples

| Time | Amount | Class |
| --- | --- | --- |
| 41505.0 | 364.19 | 1 |
| 44261.0 | 520.12 | 0 |
| 35484.0 | 31.0 | 0 |
| 167123.0 | 1.5 | 0 |
| 168473.0 | 0.89 | 0 |
| 67878.0 | 100.0 | 0 |
| 159763.0 | 16.99 | 0 |
| 139631.0 | 8.95 | 0 |
| 133944.0 | 10.0 | 0 |
| 58769.0 | 101.49 | 0 |

## Unmapped Source Categories (Missing from `mapping.yaml`)

| Source | Raw Category | Affected Rows |
| --- | --- | ---: |
| mitulshah | Utilities & Services | 10,110 |
| mitulshah | Financial Services | 10,081 |
| mitulshah | Entertainment & Recreation | 10,037 |
| mitulshah | Healthcare & Medical | 10,025 |
| mitulshah | Shopping & Retail | 10,002 |
| mitulshah | Charity & Donations | 9,857 |
| mitulshah | Government & Legal | 9,850 |
| expense_tracker_002 | Food & Drink | 583 |
| expense_tracker_002 | Bills & Fees | 287 |
| expense_tracker_002 | <NULL> | 161 |
| expense_tracker_002 | Allowance | 6 |
| expense_tracker_002 | Household | 6 |
| expense_tracker_002 | Social Life | 5 |
| expense_tracker_002 | Petty Cash | 1 |
| expense_tracker_002 | Gift | 1 |
| expense_tracker_002 | Beauty | 1 |
| expense_tracker_002 | Self-Development | 1 |
