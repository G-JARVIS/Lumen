"""Robustness and explanation tests for Model A (TF-IDF + LinearSVC)."""

from __future__ import annotations

from ml.models.categorizer.tfidf_model import TfidfCategorizer


def _build_fitted_model() -> TfidfCategorizer:
    texts = [
        "UPI/123456789/ZOMATO ORDER/okicici",
        "POS/4321/SWIGGY BANGALORE/IN",
        "UPI/987654321/UBER INDIA/ybl",
        "POS/1111/OLA CABS/DELHI",
        "UPI/555555555/ZEPTO GROCERY/paytm",
        "UPI/666666666/BLINKIT MART/axl",
        "UPI/777777777/APOLLO PHARMACY/okaxis",
        "POS/2222/1MG HEALTH/MUMBAI",
        "ACH/DR/NETFLIX INDIA/SUB",
        "UPI/888888888/SPOTIFY/ibl",
    ]
    labels = [
        "Food & Dining",
        "Food & Dining",
        "Transport",
        "Transport",
        "Groceries",
        "Groceries",
        "Health",
        "Health",
        "Entertainment",
        "Entertainment",
    ]
    # Train with use_rules=False to test ML robustness & n-gram explanations directly
    return TfidfCategorizer(classifier_type="svc", use_rules=False, random_state=42).fit(texts, labels)


def test_case_invariance() -> None:
    model = _build_fitted_model()
    pairs = [
        ("UPI/111/ZOMATO ORDER/okicici", "upi/111/zomato order/okicici"),
        ("POS/222/UBER INDIA/DELHI", "pos/222/uber india/delhi"),
        ("UPI/333/APOLLO PHARMACY/ybl", "upi/333/apollo pharmacy/ybl"),
    ]
    matches = sum(
        model.predict([a])[0][0] == model.predict([b])[0][0] for a, b in pairs
    )
    assert matches == len(pairs), f"Expected 100% case invariance, got {matches}/{len(pairs)}"


def test_order_id_invariance() -> None:
    model = _build_fitted_model()
    pairs = [
        ("UPI/100000001/ZOMATO ORDER/okicici", "UPI/999888777/ZOMATO ORDER/okicici"),
        ("UPI/222333444/UBER INDIA/ybl", "UPI/555666777/UBER INDIA/ybl"),
        ("UPI/333444555/BLINKIT MART/axl", "UPI/888999000/BLINKIT MART/axl"),
    ]
    matches = sum(
        model.predict([a])[0][0] == model.predict([b])[0][0] for a, b in pairs
    )
    assert matches / len(pairs) >= 1.0


def test_upi_handle_suffix_invariance() -> None:
    model = _build_fitted_model()
    base = "UPI/444555666/ZEPTO GROCERY"
    handles = ["okicici", "ybl", "paytm", "axl", "ibl", "okaxis"]
    preds = [model.predict([f"{base}/{h}"])[0][0] for h in handles]
    assert len(set(preds)) == 1, f"Predictions varied across UPI handles: {preds}"


def test_typo_tolerance() -> None:
    model = _build_fitted_model()
    pairs = [
        ("UPI/123/ZOMATO ORDER/okicici", "UPI/123/ZOMTO ORDR/okicici"),
        ("POS/4321/SWIGGY BANGALORE/IN", "POS/4321/SWIGY BANGLORE/IN"),
        ("UPI/555/ZEPTO GROCERY/paytm", "UPI/555/ZEPTOO GROCERY/paytm"),
        ("UPI/777/APOLLO PHARMACY/okaxis", "UPI/777/APOLO PHARMAC/okaxis"),
    ]
    matches = sum(
        model.predict([a])[0][0] == model.predict([b])[0][0] for a, b in pairs
    )
    assert matches / len(pairs) >= 0.75, f"Typo tolerance {matches}/{len(pairs)} < 0.75"


def test_top_ngram_explanations_returned() -> None:
    model = _build_fitted_model()
    preds = model.predict(["UPI/123/ZOMATO ORDER/okicici", "UPI/777/APOLLO PHARMACY/okaxis"])
    for label, conf, feats in preds:
        assert isinstance(label, str) and len(label) > 0
        assert 0.0 <= conf <= 1.0
        assert isinstance(feats, list) and 1 <= len(feats) <= 3
        assert all(isinstance(f, str) and ("char__" in f or "word__" in f) for f in feats)
