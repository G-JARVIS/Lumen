# ADR-0005: ML Data Layer, Text Normalisation, and Leakage-Free Splitting

- **Status**: Accepted
- **Date**: 2026-12-05

## Context

Lumen's ML models (`Categorizer`, `Forecaster`, `AnomalyDetector`) require a reproducible, leakage-free offline data pipeline in `ml/` that combines external dataset downloaders, a unified monetary schema (integer minor units only), Indian banking narration normalisation, an extended labelled synthetic dataset (50k+ rows), and exploratory analysis—without introducing `pandas`/`pyarrow` dependencies into `apps/api`.

## Decisions

1. **Isolated ML Package (`ml/pyproject.toml`) & Dependency-Free Simulator Boundary**:
   - Added `ml/pyproject.toml` for offline ML tooling (`pandas`, `pyarrow`, `pyyaml`, `datasets`, `kaggle`, `matplotlib`, `seaborn`, `pytest`, `ruff`, `black`, `mypy --strict`).
   - Kept `ml/data/simulator.py` top-level imports dependency-free (`apps/api` imports `iter_transactions` / `generate_transactions`), using lazy imports inside `generate_labelled_dataset`.

2. **Unified Schema & Explicit Category Mapping (`ml/data/schema.py`, `ml/data/mapping.yaml`)**:
   - Standardized all records to `(description, merchant_norm, amount_minor, category, occurred_at, source_dataset)` plus ground-truth `is_anomaly`, `is_label_noisy`, and `raw_category` metadata.
   - Enforced `amount_minor` as non-negative `int64` (never `float`) and mapped all source labels to Lumen's 14 canonical top-level categories via `ml/data/mapping.yaml`.

3. **Deterministic Text Normaliser (`ml/features/text.py`)**:
   - Implemented `normalize_text` and `extract_merchant` to lowercase, strip UPI VPAs/refs/UTRs/dates/card masks/rail tokens/corporate suffixes, expand banking abbreviations, and resolve merchant aliases (e.g. `SWGY`, `SWIGGY*ORDER` -> `swiggy`).

4. **Extended 50k+ Labelled Simulator (`generate_labelled_dataset`)**:
   - Extended `ml/data/simulator.py` to generate 55,000 seeded, reproducible transactions across all 14 canonical categories with realistic narration noise, OCR/typing typos (~12%), uniform label noise (~3%), and ground-truth `is_anomaly` flags.

5. **Chronological Split & Frozen Test Set (`ml/data/split.py`, `ml/data/DATA_CARD.md`)**:
   - Implemented `time_based_split` (70% train / 15% val / 15% test) sorted stably by `occurred_at` to prevent temporal leakage.
   - Froze `ml/data/processed/test.parquet` with `test.parquet.sha256` and documented dataset licences, Kaggle/Mendeley credential/download steps, leakage rules, and synthetic-data optimism limitations in `ml/data/DATA_CARD.md`.

## Consequences

- Running `make data` (or `python -m ml.data.build_dataset`) deterministically produces `train.parquet`, `val.parquet`, `test.parquet`, and `test.parquet.sha256` under `ml/data/processed/` (gitignored).
- `apps/api` continues to import `ml.data.simulator` with zero new runtime dependencies.
