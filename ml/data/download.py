"""Reproducible dataset downloaders for Lumen ML (raw data is gitignored).

Supports:
- Hugging Face: `mitulshah/transaction-categorization` (deterministic streaming sample)
- Hugging Face: `Expense-Tracker-002/Dataset`
- Hugging Face: `ARUNAGIRINATHAN/Transaction_Dataset`
- Kaggle: `mlg-ulb/creditcardfraud` (via `kaggle` API; requires credentials)
- Mendeley: `MoneyData` (documents manual download & verifies local placement)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

DEFAULT_RAW_DIR = Path(__file__).resolve().parent / "raw"
DEFAULT_MITULSHAH_SAMPLE = 100_000


def _resolve_hf_token() -> str | bool | None:
    """Return HF_TOKEN from env, or True if logged in via `hf auth login`, else None."""
    env_token = os.getenv("HF_TOKEN")
    if env_token:
        return env_token
    try:
        from huggingface_hub import get_token

        if get_token():
            return True
    except ImportError:
        pass
    return None


def _print_hf_access_help(repo_id: str, reason: str) -> None:
    print(
        f"[hf] Error accessing dataset '{repo_id}': {reason}\n"
        "To resolve:\n"
        f"  1. Open the dataset page (https://huggingface.co/datasets/{repo_id}) "
        "and accept the terms.\n"
        "  2. Create a read token at https://huggingface.co/settings/tokens.\n"
        "  3. Run `hf auth login` or set the HF_TOKEN environment variable.",
        file=sys.stderr,
    )


def _compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(
    data_path: Path,
    *,
    source: str,
    sample_size: int | None,
    seed: int | None,
    df: pd.DataFrame | None = None,
) -> Path:
    """Write `<data_path>.manifest.json` next to a downloaded Parquet/CSV file."""
    if df is None:
        if data_path.suffix == ".parquet":
            df = pd.read_parquet(data_path)
        else:
            df = pd.read_csv(data_path)

    manifest: dict[str, Any] = {
        "row_count": int(len(df)),
        "columns": [str(c) for c in df.columns],
        "source": source,
        "sample_size": sample_size,
        "seed": seed,
        "sha256": _compute_sha256(data_path),
        "timestamp": datetime.now(UTC).isoformat(),
        "file_name": data_path.name,
    }
    manifest_path = Path(f"{data_path}.manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest_path


def download_huggingface_dataset(
    repo_id: str,
    out_path: Path,
    *,
    sample: int | None = None,
    seed: int = 42,
) -> Path:
    """Download a Hugging Face dataset split to Parquet, optionally streaming-sampled.

    When `sample` is provided, streams the dataset and shuffles with a 10,000-row
    buffer before taking `sample` rows to avoid ordering bias. Writes a
    `manifest.json` alongside the Parquet file.
    """
    from datasets import load_dataset
    from datasets.exceptions import DatasetNotFoundError
    from huggingface_hub.errors import GatedRepoError, HfHubHTTPError

    out_path.parent.mkdir(parents=True, exist_ok=True)
    token = _resolve_hf_token()

    try:
        if sample is not None:
            ds = load_dataset(repo_id, split="train", streaming=True, token=token)
            shuffled = ds.shuffle(seed=seed, buffer_size=10_000).take(sample)
            df = pd.DataFrame(list(shuffled))
        else:
            ds = load_dataset(repo_id, split="train", token=token)
            df = ds.to_pandas()
    except (DatasetNotFoundError, GatedRepoError, HfHubHTTPError, PermissionError) as exc:
        _print_hf_access_help(repo_id, str(exc))
        raise SystemExit(1) from None

    df.to_parquet(out_path, index=False)

    manifest_path = write_manifest(
        out_path,
        source=f"https://huggingface.co/datasets/{repo_id}",
        sample_size=sample,
        seed=seed,
        df=df,
    )

    print(f"[hf] Saved {len(df):,} rows from {repo_id} -> {out_path}")
    print(f"[hf] Wrote manifest -> {manifest_path}")
    return out_path


def download_kaggle_credit_card_fraud(out_dir: Path) -> Path:
    """Download Kaggle `mlg-ulb/creditcardfraud` using the official Kaggle API.

    Requires either `~/.kaggle/kaggle.json` or `KAGGLE_USERNAME` + `KAGGLE_KEY`
    environment variables.
    """
    kaggle_json = Path.home() / ".kaggle" / "kaggle.json"
    has_env = bool(os.getenv("KAGGLE_USERNAME") and os.getenv("KAGGLE_KEY"))
    if not kaggle_json.exists() and not has_env:
        raise RuntimeError(
            "Kaggle credentials not found. Place kaggle.json in ~/.kaggle/kaggle.json "
            "or set KAGGLE_USERNAME and KAGGLE_KEY environment variables. "
            "See ml/data/DATA_CARD.md for setup instructions."
        )

    from kaggle.api.kaggle_api_extended import KaggleApi

    out_dir.mkdir(parents=True, exist_ok=True)
    api = KaggleApi()
    api.authenticate()
    api.dataset_download_files(
        "mlg-ulb/creditcardfraud",
        path=str(out_dir),
        unzip=True,
    )
    target = out_dir / "creditcard.csv"
    manifest_path = write_manifest(
        target,
        source="https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud",
        sample_size=None,
        seed=None,
    )
    print(f"[kaggle] Downloaded mlg-ulb/creditcardfraud -> {target}")
    print(f"[kaggle] Wrote manifest -> {manifest_path}")
    return target


def check_mendeley_moneydata(out_dir: Path) -> Path:
    """Check for manually downloaded Mendeley MoneyData archive/CSV.

    Mendeley Data requires an interactive browser/API download in some regions.
    If not found locally, prints clear manual download instructions.
    """
    target_dir = out_dir / "moneydata"
    target_dir.mkdir(parents=True, exist_ok=True)
    existing = list(target_dir.glob("*.csv")) + list(target_dir.glob("*.xlsx"))
    if existing:
        print(f"[mendeley] Found MoneyData files: {[p.name for p in existing]}")
        return existing[0]

    print(
        "[mendeley] MoneyData not found in ml/data/raw/moneydata/.\n"
        "  Manual download steps:\n"
        "  1. Visit Mendeley Data and search for 'MoneyData' personal finance transactions.\n"
        "  2. Download the CSV/XLSX files and place them in: "
        f"{target_dir}\n"
        "  See ml/data/DATA_CARD.md for dataset details and licence."
    )
    return target_dir


def regenerate_manifests(raw_dir: Path = DEFAULT_RAW_DIR) -> list[Path]:
    """Regenerate per-source `.manifest.json` files for already-downloaded datasets."""
    known: list[tuple[Path, str, int | None, int | None]] = [
        (
            raw_dir / "mitulshah_transaction_categorization_100k.parquet",
            "https://huggingface.co/datasets/mitulshah/transaction-categorization",
            DEFAULT_MITULSHAH_SAMPLE,
            42,
        ),
        (
            raw_dir / "expense_tracker_002.parquet",
            "https://huggingface.co/datasets/Expense-Tracker-002/Dataset",
            None,
            42,
        ),
        (
            raw_dir / "arunagirinathan_transaction_dataset.parquet",
            "https://huggingface.co/datasets/ARUNAGIRINATHAN/Transaction_Dataset",
            None,
            42,
        ),
        (
            raw_dir / "creditcard" / "creditcard.csv",
            "https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud",
            None,
            None,
        ),
        (
            raw_dir / "kaggle_creditcardfraud" / "creditcard.csv",
            "https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud",
            None,
            None,
        ),
    ]
    written: list[Path] = []
    for path, source, sample_size, seed in known:
        if path.exists():
            mpath = write_manifest(path, source=source, sample_size=sample_size, seed=seed)
            print(f"[manifest] Wrote {mpath}")
            written.append(mpath)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download external ML datasets into ml/data/raw/")
    parser.add_argument(
        "--dataset",
        choices=(
            "all",
            "mitulshah",
            "expense_tracker",
            "arunagirinathan",
            "kaggle_fraud",
            "moneydata",
        ),
        default="all",
        help="Which dataset to download/verify.",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument(
        "--sample",
        type=int,
        default=None,
        help=(
            "Number of rows to stream-sample "
            "(defaults to 100000 for mitulshah, None for small datasets)."
        ),
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--regenerate-manifests",
        action="store_true",
        help="Regenerate per-source .manifest.json files for existing raw datasets.",
    )
    args = parser.parse_args(argv)

    out: Path = args.output_dir
    if args.regenerate_manifests:
        regenerate_manifests(out)
        return 0
    if args.dataset in ("all", "mitulshah"):
        mitul_sample = DEFAULT_MITULSHAH_SAMPLE if args.sample is None else args.sample
        download_huggingface_dataset(
            "mitulshah/transaction-categorization",
            out / "mitulshah_transaction_categorization_100k.parquet",
            sample=mitul_sample,
            seed=args.seed,
        )
    if args.dataset in ("all", "expense_tracker"):
        download_huggingface_dataset(
            "Expense-Tracker-002/Dataset",
            out / "expense_tracker_002.parquet",
            sample=args.sample,
            seed=args.seed,
        )
    if args.dataset in ("all", "arunagirinathan"):
        download_huggingface_dataset(
            "ARUNAGIRINATHAN/Transaction_Dataset",
            out / "arunagirinathan_transaction_dataset.parquet",
            sample=args.sample,
            seed=args.seed,
        )
    if args.dataset in ("all", "kaggle_fraud"):
        download_kaggle_credit_card_fraud(out / "kaggle_creditcardfraud")
    if args.dataset in ("all", "moneydata"):
        check_mendeley_moneydata(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
