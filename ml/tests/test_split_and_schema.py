"""Tests for unified schema validation, category mapping, and time-based splits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from ml.data.schema import CategoryMapper, validate_unified_dataframe
from ml.data.split import freeze_splits, time_based_split, verify_frozen_test


def _make_sample_df(n: int = 100) -> pd.DataFrame:
    base = datetime(2025, 1, 1, tzinfo=UTC)
    rows = [
        {
            "description": f"UPI/{100000 + i}/SWIGGY/okaxis",
            "merchant_norm": "swiggy",
            "amount_minor": 25000 + i * 100,
            "category": "Food & Dining",
            "occurred_at": base + timedelta(hours=i),
            "source_dataset": "lumen_simulator",
            "is_anomaly": i == 99,
            "is_label_noisy": False,
        }
        for i in range(n)
    ]
    return pd.DataFrame(rows)


def test_category_mapper_from_yaml() -> None:
    mapper = CategoryMapper.from_yaml()
    assert mapper.map_category("Food & Dining") == "Food & Dining"
    assert mapper.map_category("Housing & Rent") == "Rent"
    assert mapper.map_category("healthcare") == "Health"
    assert mapper.map_category("unknown_xyz") == "Others"


def test_validate_unified_dataframe_rejects_float_money() -> None:
    df = _make_sample_df(10)
    df["amount_minor"] = df["amount_minor"].astype(float)
    with pytest.raises(ValueError, match="not float"):
        validate_unified_dataframe(df)


def test_validate_unified_dataframe_rejects_unknown_category() -> None:
    df = _make_sample_df(10)
    df.loc[0, "category"] = "NotARealCategory"
    with pytest.raises(ValueError, match="Non-canonical"):
        validate_unified_dataframe(df)


def test_time_based_split_and_freeze_verification(tmp_path: Path) -> None:
    # Shuffle input rows to confirm split sorts chronologically
    df = _make_sample_df(100).sample(frac=1.0, random_state=7).reset_index(drop=True)
    splits = time_based_split(df, train_frac=0.70, val_frac=0.15, test_frac=0.15)

    assert len(splits.train) == 70
    assert len(splits.val) == 15
    assert len(splits.test) == 15
    assert splits.train["occurred_at"].max() < splits.val["occurred_at"].min()
    assert splits.val["occurred_at"].max() < splits.test["occurred_at"].min()

    paths = freeze_splits(splits, tmp_path)
    assert paths["train"].exists()
    assert paths["val"].exists()
    assert paths["test"].exists()
    assert paths["test_hash"].exists()
    assert verify_frozen_test(paths["test"], paths["test_hash"]) is True

    # Tamper with test.parquet and verify hash check catches it
    paths["test"].write_bytes(b"corrupted")
    assert verify_frozen_test(paths["test"], paths["test_hash"]) is False
    with pytest.raises(RuntimeError, match="failed SHA-256 verification"):
        freeze_splits(splits, tmp_path, overwrite_test=False)
