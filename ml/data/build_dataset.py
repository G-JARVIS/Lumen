"""Build processed train/val/test Parquet splits from simulator and raw datasets."""

from __future__ import annotations

import argparse
from decimal import Decimal
from pathlib import Path

import pandas as pd

from ml.data.schema import CategoryMapper, validate_unified_dataframe
from ml.data.simulator import generate_labelled_dataset
from ml.data.split import freeze_splits, time_based_split
from ml.features.text import extract_merchant, normalize_text

DEFAULT_RAW_DIR = Path(__file__).resolve().parent / "raw"
DEFAULT_PROCESSED_DIR = Path(__file__).resolve().parent / "processed"


def _to_minor_units(val: object) -> int:
    """Convert a numeric/string currency amount to non-negative integer minor units."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return 0
    return abs(int((Decimal(str(val)) * 100).to_integral_value()))


def _load_external_sources(
    raw_dir: Path,
    mapper: CategoryMapper,
) -> tuple[list[pd.DataFrame], list[str], list[str]]:
    """Load available raw datasets into unified-schema DataFrames."""
    frames: list[pd.DataFrame] = []
    used: list[str] = []
    missing: list[str] = []

    mitul_path = raw_dir / "mitulshah_transaction_categorization_100k.parquet"
    if mitul_path.exists():
        df = pd.read_parquet(mitul_path)
        descs = df["transaction_description"].fillna("").astype(str)
        countries = df["country"].astype("string")
        frames.append(
            pd.DataFrame(
                {
                    "description": descs,
                    "merchant_norm": descs.map(extract_merchant),
                    "amount_minor": pd.Series([pd.NA] * len(df), dtype="Int64"),
                    "category": df["category"].map(mapper.map_category),
                    "occurred_at": pd.NaT,
                    "source_dataset": "mitulshah",
                    "is_anomaly": False,
                    "is_label_noisy": False,
                    "raw_category": df["category"].astype(str),
                    "country": countries,
                    "is_india_like": countries.isin(["IN", "India", "IND"])
                    | (df["currency"].astype(str).str.upper() == "INR"),
                    "text_only": True,
                }
            )
        )
        used.append("mitulshah")
    else:
        missing.append("mitulshah")

    exp_path = raw_dir / "expense_tracker_002.parquet"
    if exp_path.exists():
        df = pd.read_parquet(exp_path)
        descs = df["note"].fillna("").astype(str)
        curr = df["currency"].fillna("").astype(str).str.upper()
        frames.append(
            pd.DataFrame(
                {
                    "description": descs,
                    "merchant_norm": descs.map(extract_merchant),
                    "amount_minor": pd.Series(
                        [_to_minor_units(v) for v in df["amount"]], dtype="Int64"
                    ),
                    "category": df["categories"].map(mapper.map_category),
                    "occurred_at": pd.NaT,
                    "source_dataset": "expense_tracker_002",
                    "is_anomaly": False,
                    "is_label_noisy": False,
                    "raw_category": df["categories"].astype(str),
                    "country": pd.Series([pd.NA] * len(df), dtype="string"),
                    "is_india_like": curr == "INR",
                    "text_only": True,
                }
            )
        )
        used.append("expense_tracker_002")
    else:
        missing.append("expense_tracker_002")

    arun_path = raw_dir / "arunagirinathan_transaction_dataset.parquet"
    if arun_path.exists():
        df = pd.read_parquet(arun_path)
        descs = df["description"].fillna("").astype(str)
        frames.append(
            pd.DataFrame(
                {
                    "description": descs,
                    "merchant_norm": descs.map(extract_merchant),
                    "amount_minor": pd.Series(
                        [_to_minor_units(v) for v in df["amount"]], dtype="Int64"
                    ),
                    "category": df["category"].map(mapper.map_category),
                    "occurred_at": pd.to_datetime(df["date"], utc=True, errors="coerce"),
                    "source_dataset": "arunagirinathan",
                    "is_anomaly": False,
                    "is_label_noisy": False,
                    "raw_category": df["category"].astype(str),
                    "country": pd.Series(["IN"] * len(df), dtype="string"),
                    "is_india_like": True,
                    "text_only": False,
                }
            )
        )
        used.append("arunagirinathan")
    else:
        missing.append("arunagirinathan")

    return frames, used, missing


def build_dataset(
    *,
    raw_dir: Path = DEFAULT_RAW_DIR,
    output_dir: Path = DEFAULT_PROCESSED_DIR,
    target_rows: int = 55_000,
    seed: int = 42,
    overwrite_test: bool = False,
) -> dict[str, Path]:
    """Generate, combine, deduplicate, split, and freeze Parquet datasets."""
    mapper = CategoryMapper.from_yaml()

    sim_records = generate_labelled_dataset(
        target_rows=target_rows,
        seed=seed,
        mapper=mapper,
    )
    sim_df = pd.DataFrame.from_records(sim_records)
    sim_df["country"] = pd.Series(["IN"] * len(sim_df), dtype="string")
    sim_df["is_india_like"] = True
    sim_df["text_only"] = False

    ext_frames, used_ext, missing_ext = _load_external_sources(raw_dir, mapper)
    used_sources = ["lumen_simulator", *used_ext]
    print(f"[data] Sources used: {used_sources}")
    if missing_ext:
        print(f"[data] Sources missing (skipped): {missing_ext}")

    combined = pd.concat([sim_df, *ext_frames], ignore_index=True)
    before_dedup = len(combined)

    # Deduplicate on normalised description + label BEFORE splitting to prevent leakage
    combined["_dedup_key"] = combined["description"].map(normalize_text)
    combined = combined.drop_duplicates(subset=["_dedup_key", "category"]).drop(
        columns=["_dedup_key"]
    )
    after_dedup = len(combined)
    print(
        f"[data] Deduplicated on (normalised_description, category): "
        f"{before_dedup:,} -> {after_dedup:,} rows ({before_dedup - after_dedup:,} removed)"
    )

    unified_df = validate_unified_dataframe(combined, mapper=mapper)
    splits = time_based_split(unified_df, train_frac=0.70, val_frac=0.15, test_frac=0.15)
    paths = freeze_splits(splits, output_dir, overwrite_test=overwrite_test)

    print("[data] Final per-source row counts:")
    for src, cnt in unified_df["source_dataset"].value_counts().items():
        print(f"  - {src}: {cnt:,}")

    print("[data] Final per-category counts:")
    for cat, cnt in unified_df["category"].value_counts().items():
        print(f"  - {cat}: {cnt:,}")

    print(
        f"[data] Split sizes: train={len(splits.train):,}, "
        f"val={len(splits.val):,}, test={len(splits.test):,}"
    )
    print(f"[data] Frozen test hash: {paths['test_hash'].read_text(encoding='utf-8').strip()}")
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build ML train/val/test Parquet splits.")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_PROCESSED_DIR)
    parser.add_argument("--rows", type=int, default=55_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--overwrite-test",
        action="store_true",
        help="Re-generate and re-freeze test.parquet and its SHA-256 hash.",
    )
    args = parser.parse_args(argv)

    build_dataset(
        raw_dir=args.raw_dir,
        output_dir=args.output_dir,
        target_rows=args.rows,
        seed=args.seed,
        overwrite_test=args.overwrite_test,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
