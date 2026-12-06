"""Tests for per-source manifest generation."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from ml.data.download import regenerate_manifests, write_manifest


def test_write_manifest_and_regenerate(tmp_path: Path) -> None:
    pq_path = tmp_path / "mitulshah_transaction_categorization_100k.parquet"
    df = pd.DataFrame({"transaction_description": ["SWIGGY"], "category": ["Food"]})
    df.to_parquet(pq_path, index=False)

    manifest_path = write_manifest(
        pq_path,
        source="https://huggingface.co/datasets/mitulshah/transaction-categorization",
        sample_size=100_000,
        seed=42,
        df=df,
    )
    assert (
        manifest_path
        == tmp_path / "mitulshah_transaction_categorization_100k.parquet.manifest.json"
    )
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert data["row_count"] == 1
    assert data["columns"] == ["transaction_description", "category"]
    assert data["sample_size"] == 100_000
    assert data["seed"] == 42
    assert len(data["sha256"]) == 64

    manifest_path.unlink()
    written = regenerate_manifests(tmp_path)
    assert manifest_path in written
    assert manifest_path.exists()
