"""Time-based train/val/test split and frozen test-set integrity utilities."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pandas as pd


@dataclass(frozen=True, slots=True)
class SplitResult:
    """Container for chronological train, validation, and test DataFrames."""

    train: pd.DataFrame
    val: pd.DataFrame
    test: pd.DataFrame


def time_based_split(
    df: pd.DataFrame,
    *,
    train_frac: float = 0.70,
    val_frac: float = 0.15,
    test_frac: float = 0.15,
    timestamp_col: str = "occurred_at",
) -> SplitResult:
    """Split a DataFrame chronologically without temporal leakage.

    Rows are sorted stably by `timestamp_col` ascending and partitioned
    contiguously so `max(train) <= min(val) <= min(test)`.
    """
    if train_frac <= 0 or val_frac <= 0 or test_frac <= 0:
        raise ValueError("All split fractions must be positive")
    if abs((train_frac + val_frac + test_frac) - 1.0) > 1e-6:
        raise ValueError("Split fractions must sum to 1.0")
    if timestamp_col not in df.columns:
        raise ValueError(f"Missing timestamp column: {timestamp_col!r}")
    if len(df) < 3:
        raise ValueError("Need at least 3 rows to split into train/val/test")

    dated = df[df[timestamp_col].notna()].sort_values(timestamp_col, kind="mergesort")
    undated = df[df[timestamp_col].isna()]

    def _split_part(part: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        n = len(part)
        if n == 0:
            return part, part, part
        if n < 3:
            return part, part.iloc[0:0], part.iloc[0:0]
        t_end = max(1, int(n * train_frac))
        v_end = min(n - 1, max(t_end + 1, int(n * (train_frac + val_frac))))
        return part.iloc[:t_end], part.iloc[t_end:v_end], part.iloc[v_end:]

    d_tr, d_va, d_te = _split_part(dated)
    u_tr, u_va, u_te = _split_part(undated)

    return SplitResult(
        train=pd.concat([d_tr, u_tr], ignore_index=True),
        val=pd.concat([d_va, u_va], ignore_index=True),
        test=pd.concat([d_te, u_te], ignore_index=True),
    )


def compute_file_sha256(path: Path) -> str:
    """Compute hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_frozen_test(test_path: Path, hash_path: Path | None = None) -> bool:
    """Verify that `test_path` matches its recorded SHA-256 hash file."""
    resolved_hash_path = hash_path or Path(f"{test_path}.sha256")
    if not test_path.exists() or not resolved_hash_path.exists():
        raise FileNotFoundError(
            f"Missing frozen test or hash file: {test_path} / {resolved_hash_path}"
        )
    expected = resolved_hash_path.read_text(encoding="utf-8").strip().split()[0]
    actual = compute_file_sha256(test_path)
    return actual == expected


def freeze_splits(
    splits: SplitResult,
    output_dir: Path,
    *,
    overwrite_test: bool = False,
) -> dict[str, Path]:
    """Persist train/val/test Parquet files and freeze test.parquet with a SHA-256 hash."""
    output_dir.mkdir(parents=True, exist_ok=True)
    train_path = output_dir / "train.parquet"
    val_path = output_dir / "val.parquet"
    test_path = output_dir / "test.parquet"
    test_hash_path = output_dir / "test.parquet.sha256"

    splits.train.to_parquet(train_path, index=False)
    splits.val.to_parquet(val_path, index=False)

    if test_path.exists() and test_hash_path.exists() and not overwrite_test:
        if not verify_frozen_test(test_path, test_hash_path):
            raise RuntimeError(
                f"Frozen test set {test_path} failed SHA-256 verification against {test_hash_path}"
            )
    else:
        splits.test.to_parquet(test_path, index=False)
        sha = compute_file_sha256(test_path)
        test_hash_path.write_text(f"{sha}  {test_path.name}\n", encoding="utf-8")

    return {
        "train": train_path,
        "val": val_path,
        "test": test_path,
        "test_hash": test_hash_path,
    }
