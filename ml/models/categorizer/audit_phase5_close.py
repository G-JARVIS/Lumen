"""Audit 40 high-confidence simulator errors and cross-source merchant label conventions."""

from __future__ import annotations

import pandas as pd

from ml.features.text import normalize_text
from ml.models.categorizer.tfidf_model import TfidfCategorizer


def main() -> None:
    train_df = pd.read_parquet("ml/data/processed/train_rebalanced.parquet")
    val_df = pd.read_parquet("ml/data/processed/val_rebalanced.parquet")
    test_df = pd.read_parquet("ml/data/frozen/final_test.parquet")
    full_df = pd.concat([train_df, val_df, test_df], ignore_index=True)

    # 1. Test-label audit on simulator rows in final_test
    model = TfidfCategorizer.load("ml/artifacts/categorizer/model_a_final.joblib")  # type: ignore[arg-type]
    sim_test = test_df[test_df["source_dataset"] == "lumen_simulator"].copy()
    preds = model.predict(sim_test["description"].astype(str).tolist())
    sim_test["pred"] = [p[0] for p in preds]
    sim_test["conf"] = [p[1] for p in preds]

    wrong_hc = sim_test[(sim_test["category"] != sim_test["pred"]) & (sim_test["conf"] >= 0.98)]
    print(
        f"=== 1. TEST-LABEL AUDIT (simulator wrong with conf >= 0.98: {len(wrong_hc)}/{len(sim_test)}) ==="
    )
    if "is_label_noisy" in wrong_hc.columns:
        print(
            f"is_label_noisy counts in wrong_hc: {wrong_hc['is_label_noisy'].value_counts().to_dict()}"
        )
    for _, r in wrong_hc.head(40).iterrows():
        print(
            f"  RAW={r['description']!r} | raw_cat={r['raw_category']} | "
            f"test_cat={r['category']} | pred={r['pred']} ({r['conf']:.3f}) | noisy={r.get('is_label_noisy')}"
        )

    # 2. Cross-source merchant label audit
    print("\n=== 2. CROSS-SOURCE MERCHANT LABEL AUDIT ===")
    target_merchants = [
        "blinkit",
        "zepto",
        "instamart",
        "irctc",
        "ola",
        "uber",
        "netflix",
        "amazon",
        "swiggy",
        "zomato",
    ]
    full_df["norm"] = full_df["description"].astype(str).map(normalize_text)
    for m in target_merchants:
        sub = full_df[full_df["norm"].str.contains(m, na=False)]
        if len(sub) > 0:
            grp = sub.groupby(["source_dataset", "category"]).size().reset_index(name="count")
            print(f"\nMerchant '{m}' ({len(sub)} rows):")
            print(grp.to_string(index=False))

    # Also find all merchant_norm values with >1 distinct category across full_df
    m_nunique = full_df.groupby("merchant_norm")["category"].nunique()
    multi = m_nunique[m_nunique > 1].index.tolist()
    print(f"\nTotal merchant_norm with >1 category: {len(multi)} -> {multi[:25]}")


if __name__ == "__main__":
    main()
