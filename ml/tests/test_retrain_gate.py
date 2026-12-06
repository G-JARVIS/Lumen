from pathlib import Path

from ml.models.categorizer.retrain import (
    FeedbackRecord,
    filter_validated_feedback,
    retrain_categorizer,
)
from ml.models.categorizer.tfidf_model import TfidfCategorizer


def test_filter_validated_feedback_requires_n_distinct_users() -> None:
    records = [
        # Only 2 distinct users for merchant_a -> filtered out when N=3
        FeedbackRecord("u1", "merchant_a", "UPI/merchant_a", "Groceries"),
        FeedbackRecord("u1", "merchant_a", "UPI/merchant_a", "Groceries"),
        FeedbackRecord("u2", "merchant_a", "UPI/merchant_a", "Groceries"),
        # 3 distinct users for merchant_b -> kept
        FeedbackRecord("u1", "merchant_b", "UPI/merchant_b", "Food & Dining"),
        FeedbackRecord("u2", "merchant_b", "UPI/merchant_b", "Food & Dining"),
        FeedbackRecord("u3", "merchant_b", "UPI/merchant_b", "Food & Dining"),
    ]
    validated = filter_validated_feedback(records, min_distinct_users=3)
    assert len(validated) == 3
    assert all(lbl == "Food & Dining" for _, lbl in validated)


def test_retrain_promotes_only_when_val_beats_bootstrap_noise_and_no_class_drop(
    tmp_path: Path,
) -> None:
    base_train_texts = [
        "swiggy food order",
        "zomato dinner",
        "blinkit grocery",
        "zepto vegetables",
        "uber cab ride",
        "ola auto trip",
        "netflix monthly",
        "spotify subscription",
    ] * 3
    base_train_labels = [
        "Food & Dining",
        "Food & Dining",
        "Groceries",
        "Groceries",
        "Transport",
        "Transport",
        "Entertainment",
        "Entertainment",
    ] * 3

    val_texts = [
        "swiggy lunch",
        "blinkit milk",
        "uber airport",
        "netflix plan",
        "customteaartisan shop",
    ] * 6
    val_labels = [
        "Food & Dining",
        "Groceries",
        "Transport",
        "Entertainment",
        "Food & Dining",
    ] * 6

    test_texts = ["swiggy biryani", "zepto fruits", "ola ride", "spotify premium"]
    test_labels = ["Food & Dining", "Groceries", "Transport", "Entertainment"]

    weak_model = TfidfCategorizer(classifier_type="lr", use_rules=False, random_state=42)
    weak_model.fit(
        ["blinkit grocery", "uber cab", "netflix sub", "customteaartisan shop"] * 3,
        ["Groceries", "Transport", "Entertainment", "Transport"] * 3,
    )
    cur_path = tmp_path / "current_weak.joblib"
    weak_model.save(cur_path)

    feedback = [
        FeedbackRecord(f"user_{i}", "customteaartisan", "customteaartisan shop", "Food & Dining")
        for i in range(5)
    ]

    promoted_res = retrain_categorizer(
        train_texts=base_train_texts,
        train_labels=base_train_labels,
        val_texts=val_texts,
        val_labels=val_labels,
        test_texts=test_texts,
        test_labels=test_labels,
        feedback_samples=feedback,
        min_distinct_users=3,
        current_artifact_path=cur_path,
        output_dir=tmp_path,
        candidate_version="v_cand_1",
    )
    assert promoted_res["promoted"] is True
    assert promoted_res["delta_macro_f1"] > promoted_res["bootstrap_noise_se"]
    assert promoted_res["min_class_delta"] >= -0.03
    assert Path(str(promoted_res["candidate_artifact_path"])).is_file()

    # Re-running against the already-promoted model -> delta=0 <= noise -> rejected
    strong_path = Path(str(promoted_res["candidate_artifact_path"]))
    rejected_res = retrain_categorizer(
        train_texts=base_train_texts,
        train_labels=base_train_labels,
        val_texts=val_texts,
        val_labels=val_labels,
        test_texts=test_texts,
        test_labels=test_labels,
        feedback_samples=feedback,
        min_distinct_users=3,
        current_artifact_path=strong_path,
        output_dir=tmp_path,
        candidate_version="v_cand_2",
    )
    assert rejected_res["promoted"] is False
    assert rejected_res["candidate_artifact_path"] is None
