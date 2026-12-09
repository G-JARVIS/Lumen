"""Mapping audit, duplicate conflict check, and simulator error analysis."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from ml.features.text import normalize_text
from ml.models.categorizer.tfidf_model import TfidfCategorizer


def main() -> None:
    train_df = pd.read_parquet("ml/data/processed/train.parquet")
    val_df = pd.read_parquet("ml/data/processed/val.parquet")
    test_df = pd.read_parquet("ml/data/processed/test.parquet")
    full_df = pd.concat([train_df, val_df, test_df], ignore_index=True)

    print("=== 1. MAPPING AUDIT (source_dataset, raw_category -> category) ===")
    mapping = (
        full_df.groupby(["source_dataset", "raw_category", "category"], dropna=False)
        .size()
        .reset_index(name="count")
        .sort_values(["source_dataset", "count"], ascending=[True, False])
    )
    print(mapping.to_string(index=False))

    print("\n=== SHARE OF 'Others' PER SOURCE ===")
    for src, grp in full_df.groupby("source_dataset"):
        others_pct = 100.0 * (grp["category"] == "Others").mean()
        print(f"  {src}: {others_pct:.2f}% ({(grp['category'] == 'Others').sum()}/{len(grp)})")

    print("\n=== DUPLICATE NORMALIZED TEXTS WITH CONFLICTING LABELS ===")
    full_df["norm_text"] = full_df["description"].astype(str).map(normalize_text)
    label_counts = full_df.groupby("norm_text")["category"].nunique()
    conflicting = label_counts[label_counts > 1]
    print(f"Conflicting normalized texts: {len(conflicting)}")
    if len(conflicting) > 0:
        sample_conflicts = full_df[full_df["norm_text"].isin(conflicting.index[:10])][
            ["norm_text", "category", "source_dataset"]
        ].drop_duplicates()
        print(sample_conflicts.to_string(index=False))

    print("\n=== 2. SIMULATOR FRACTION IN TRAIN ===")
    sim_train = (train_df["source_dataset"] == "lumen_simulator").sum()
    print(
        f"Simulator rows in train: {sim_train}/{len(train_df)} ({100.0 * sim_train / len(train_df):.2f}%)"
    )

    model_path = Path("ml/artifacts/categorizer/model_a_best.joblib")
    if not model_path.exists():
        print("model_a_best.joblib not found; skipping error analysis.")
        return

    model = TfidfCategorizer.load(model_path)
    sim_test = test_df[test_df["source_dataset"] == "lumen_simulator"].copy()
    preds = model.predict(sim_test["description"].astype(str).tolist())
    sim_test["pred_label"] = [p[0] for p in preds]
    sim_test["confidence"] = [p[1] for p in preds]
    sim_test["norm_text"] = sim_test["description"].astype(str).map(normalize_text)

    mis = sim_test[sim_test["category"] != sim_test["pred_label"]].head(50)
    print(f"\n=== 50 MISCLASSIFIED SIMULATOR TEST ROWS (out of {len(sim_test)} total) ===")
    for _, r in mis.iterrows():
        print(
            f"RAW: {r['description']!r} | NORM: {r['norm_text']!r} | "
            f"TRUE: {r['category']} | PRED: {r['pred_label']} ({r['confidence']:.3f})"
        )


if __name__ == "__main__":
    main()
