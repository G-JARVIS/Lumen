"""Unit test verifying sample_weight actually changes LinearSVC and LR decision values."""

from __future__ import annotations

import numpy as np

from ml.models.categorizer.tfidf_model import TfidfCategorizer


def test_sample_weight_changes_svc_and_lr_decisions() -> None:
    texts = [
        "upi swiggy food order",
        "zomato dinner delivery",
        "uber cab ride",
        "ola auto trip",
        "zepto grocery delivery",
        "blinkit vegetables",
        "swiggy instamart",
        "uber moto ride",
    ]
    labels = [
        "Food & Dining",
        "Food & Dining",
        "Transport",
        "Transport",
        "Groceries",
        "Groceries",
        "Groceries",
        "Transport",
    ]
    weights = np.array([1.0, 1.0, 1.0, 1.0, 10.0, 10.0, 10.0, 1.0])

    for clf_type in ("svc", "lr"):
        m_unw = TfidfCategorizer(classifier_type=clf_type, use_rules=False, random_state=42)
        m_unw.fit(texts, labels)
        p_unw = m_unw.predict_proba_raw(texts)

        m_w = TfidfCategorizer(classifier_type=clf_type, use_rules=False, random_state=42)
        m_w.fit(texts, labels, sample_weight=weights)
        p_w = m_w.predict_proba_raw(texts)

        assert not np.allclose(p_unw, p_w, atol=1e-4), (
            f"sample_weight had no effect on {clf_type}!"
        )
