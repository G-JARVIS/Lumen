"""Tests for the extended 50k+ labelled simulator dataset generator."""

from __future__ import annotations

from datetime import date

import pytest
from ml.data.schema import CategoryMapper
from ml.data.simulator import generate_labelled_dataset


@pytest.mark.slow
def test_generate_labelled_dataset_50k_reproducible() -> None:
    rows_a = generate_labelled_dataset(
        target_rows=50_500,
        seed=42,
        start_date=date(2024, 1, 1),
        end_date=date(2025, 12, 31),
    )
    rows_b = generate_labelled_dataset(
        target_rows=50_500,
        seed=42,
        start_date=date(2024, 1, 1),
        end_date=date(2025, 12, 31),
    )
    assert len(rows_a) == 50_500
    assert rows_a[0] == rows_b[0]
    assert rows_a[-1] == rows_b[-1]

    # Integer minor units only
    assert all(isinstance(r["amount_minor"], int) and r["amount_minor"] > 0 for r in rows_a[:500])

    # Label noise ~3% (within reasonable binomial bounds 2%..4%)
    noise_rate = sum(1 for r in rows_a if r["is_label_noisy"]) / len(rows_a)
    assert 0.02 <= noise_rate <= 0.04

    # Ground-truth anomalies present
    anomaly_rate = sum(1 for r in rows_a if r["is_anomaly"]) / len(rows_a)
    assert 0.003 <= anomaly_rate <= 0.05

    # All 14 canonical categories represented
    mapper = CategoryMapper.from_yaml()
    present_categories = {r["category"] for r in rows_a}
    assert present_categories == mapper.canonical_categories
