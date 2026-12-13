# Lumen ML Data Card

This document records the datasets, licences, credential requirements, unified schema, temporal leakage rules, and known limitations for `ml/data/`.

---

## 1. Datasets & Licences

Raw downloaded files are stored under `ml/data/raw/` and are **gitignored** (never committed).

| Dataset | Source / Identifier | Access Method | Licence | Notes |
| --- | --- | --- | --- | --- |
| **Lumen Labelled Simulator** | `ml/data/simulator.py` (`generate_labelled_dataset`) | Local deterministic generator (`seed=42`) | This repository's [LICENSE](../../LICENSE) (all rights reserved) | 55,000+ Indian UPI/POS/NEFT/IMPS/ACH transactions with typos, ~3% label noise, and ground-truth `is_anomaly` flags. |
| **Transaction Categorization** | Hugging Face: `mitulshah/transaction-categorization` | `ml/data/download.py --dataset mitulshah` (100k seeded sample) | Check Hugging Face model/dataset card (Apache-2.0 / CC-BY-4.0; verify before commercial redistribution) | Large multi-category English transaction corpus; sampled deterministically to 100k rows. |
| **Expense Tracker Dataset** | Hugging Face: `Expense-Tracker-002/Dataset` | `ml/data/download.py --dataset expense_tracker` | Check Hugging Face dataset card (open research/educational) | Personal expense descriptions and category labels. |
| **Transaction Dataset** | Hugging Face: `ARUNAGIRINATHAN/Transaction_Dataset` | `ml/data/download.py --dataset arunagirinathan` | Check Hugging Face dataset card (open research/educational) | Indian/general banking transaction narrations and categories. |
| **MoneyData** | Mendeley Data (`MoneyData`) | Manual browser download -> `ml/data/raw/moneydata/` | CC BY 4.0 (Mendeley Data standard; verify exact record page) | Personal finance transaction dataset. Requires manual download from Mendeley Data if automated fetch is blocked by CAPTCHA/auth. |
| **Credit Card Fraud Detection** | Kaggle: `mlg-ulb/creditcardfraud` | `ml/data/download.py --dataset kaggle_fraud` (Kaggle API) | Database Contents License (DbCL) v1.0 | 284,807 European card transactions (PCA features `V1..V28`, `Amount`, `Time`, `Class`). Used for anomaly detection benchmarking, not merchant text categorization. |

### Kaggle Credentials Setup

To download `mlg-ulb/creditcardfraud` via `ml/data/download.py`:
1. Create an API token in your Kaggle account settings (`Account -> Create New Token`), which downloads `kaggle.json`.
2. Place it at `~/.kaggle/kaggle.json` (Linux/macOS: `chmod 600 ~/.kaggle/kaggle.json`; Windows: `%USERPROFILE%\.kaggle\kaggle.json`), **OR** set `KAGGLE_USERNAME` and `KAGGLE_KEY` in your shell environment.
3. **Never commit `kaggle.json` or credentials to Git.**

### Mendeley MoneyData Manual Download

1. Visit Mendeley Data and search for `MoneyData`.
2. Download the CSV/XLSX archive and place it under `ml/data/raw/moneydata/`.
3. Run `python -m ml.data.download --dataset moneydata` to verify discovery.

---

## 2. Unified Schema

All processed datasets (`ml/data/processed/{train,val,test}.parquet`) conform to the schema enforced by `ml/data/schema.py`:

| Column | Type | Description |
| --- | --- | --- |
| `description` | `string` | Raw transaction narration (banking/UPI/POS string). |
| `merchant_norm` | `string` | Output of `ml.features.text.extract_merchant(description)`. |
| `amount_minor` | `int64` | Transaction amount in integer minor units (paise). **Never float.** |
| `category` | `string` | Canonical Lumen category (one of 14 top-level categories via `ml/data/mapping.yaml`). |
| `occurred_at` | `timestamp[ns, tz=UTC]` | Transaction timestamp in UTC. |
| `source_dataset` | `string` | Origin identifier (e.g. `lumen_simulator`, `mitulshah`, etc.). |
| `is_anomaly` | `bool` | Ground-truth anomaly flag (where available; `False` by default). |
| `is_label_noisy` | `bool` | Ground-truth flag indicating synthetic label noise injection (~3% in simulator). |
| `raw_category` | `string` | Pre-mapping / pre-noise source category label. |

---

## 3. Time-Based Splitting & Leakage Rules

`ml/data/split.py` performs a **strict chronological (time-based) split** (`train` -> `val` -> `test`, default 70% / 15% / 15% by `occurred_at`):

1. **No random shuffling across time**: Random splits leak future merchant variants, seasonal patterns (e.g. festival spikes), and salary/inflation drift into training.
2. **Strict temporal ordering**: `max(train.occurred_at) <= min(val.occurred_at)` and `max(val.occurred_at) <= min(test.occurred_at)` (ties at exact boundary timestamps are broken deterministically without moving future timestamps into earlier splits).
3. **Frozen test set with integrity hash**: `ml/data/processed/test.parquet` is frozen on disk alongside `ml/data/processed/test.parquet.sha256`. Any evaluation run MUST verify the SHA-256 hash before reporting test metrics, and `test.parquet` MUST NOT be inspected or tuned against during feature engineering or hyperparameter search.
4. **Fit transforms on `train` only**: TF-IDF vocabularies, scalers, target encoders, and anomaly thresholds MUST be fit exclusively on `train.parquet` and only transformed on `val.parquet` and `test.parquet`.

---

## 4. Limitations & Risks

- **Synthetic data is optimistic**: The Lumen simulator generates cleaner, more stationary merchant distributions, predictable monthly salary/rent/subscription cycles, and more separable amount ranges than real-world Indian bank statements (where P2P transfers, vague narrations like `UPI/123456/PAYMENT`, and multi-purpose merchants like Amazon/Paytm are far more ambiguous).
- **Label noise is uniform**: Real-world user re-categorisation noise is correlated with ambiguous merchants (e.g., Blinkit vs Swiggy Instamart), whereas simulated 3% label noise is uniform across categories.
- **External dataset domain shift**: Public datasets (`mitulshah`, `Expense-Tracker-002`, `kaggle_fraud`) come from different geographies, currencies, and time periods; their raw amounts and merchant names do not directly match Indian UPI/paise distributions without careful domain adaptation.
- **Class imbalance**: `Rent`, `Income`, `Education`, and `Others` appear far less frequently than `Food & Dining` or `Groceries`. Models must use macro-F1 / per-class metrics rather than accuracy alone.
