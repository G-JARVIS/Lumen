"""Simple baselines (Majority-Class and Keyword-Only) for sanity checking."""

from __future__ import annotations

from collections import Counter
import re


class MajorityClassCategorizer:
    """Always predicts the most frequent class in the training set."""

    def __init__(self) -> None:
        self.majority_label: str = "Other"
        self.majority_prob: float = 0.0

    def fit(self, labels: list[str]) -> MajorityClassCategorizer:
        counts = Counter(labels)
        label, count = counts.most_common(1)[0]
        self.majority_label = label
        self.majority_prob = count / max(len(labels), 1)
        return self

    def predict(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
    ) -> list[tuple[str, float, list[str]]]:
        return [
            (self.majority_label, self.majority_prob, [f"majority:{self.majority_label}"])
            for _ in texts
        ]


# Broad keyword dictionary for the Keyword-Only baseline.
KEYWORD_MAP: dict[str, tuple[str, ...]] = {
    "Groceries": (
        "grocery",
        "groceries",
        "supermarket",
        "mart",
        "zepto",
        "blinkit",
        "bigbasket",
        "kirana",
        "milk",
        "vegetable",
    ),
    "Food & Dining": (
        "swiggy",
        "zomato",
        "restaurant",
        "cafe",
        "coffee",
        "pizza",
        "burger",
        "dining",
        "food",
        "bakery",
    ),
    "Transport": (
        "uber",
        "ola",
        "rapido",
        "taxi",
        "cab",
        "metro",
        "bus",
        "train",
        "irctc",
        "fuel",
        "petrol",
        "diesel",
        "parking",
        "toll",
    ),
    "Bills & Utilities": (
        "electricity",
        "water",
        "gas",
        "broadband",
        "internet",
        "mobile",
        "recharge",
        "airtel",
        "jio",
        "bill",
        "utility",
    ),
    "Entertainment": (
        "netflix",
        "spotify",
        "movie",
        "cinema",
        "pvr",
        "inox",
        "hotstar",
        "game",
        "bookmyshow",
        "subscription",
    ),
    "Shopping": (
        "amazon",
        "flipkart",
        "myntra",
        "mall",
        "store",
        "apparel",
        "clothing",
        "shoes",
        "electronics",
    ),
    "Health": (
        "pharmacy",
        "medical",
        "hospital",
        "clinic",
        "doctor",
        "apollo",
        "1mg",
        "pharmeasy",
        "medicine",
        "health",
    ),
    "Income": ("salary", "payroll", "dividend", "interest", "refund", "cashback", "credit"),
    "Transfers": ("transfer", "neft", "imps", "rtgs", "upi transfer", "self"),
}


class KeywordOnlyCategorizer:
    """Predicts category by counting keyword hits; falls back to majority class."""

    def __init__(self, fallback_label: str = "Others") -> None:
        self.fallback_label = fallback_label
        self._patterns: dict[str, re.Pattern[str]] = {
            cat: re.compile(r"\b(" + "|".join(re.escape(k) for k in kws) + r")\b", re.IGNORECASE)
            for cat, kws in KEYWORD_MAP.items()
        }

    def fit(self, labels: list[str]) -> KeywordOnlyCategorizer:
        self.fallback_label = Counter(labels).most_common(1)[0][0]
        return self

    def predict(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
    ) -> list[tuple[str, float, list[str]]]:
        results: list[tuple[str, float, list[str]]] = []
        for text in texts:
            best_cat = self.fallback_label
            best_hits = 0
            matched_terms: list[str] = []
            for cat, pat in self._patterns.items():
                hits = pat.findall(text)
                if len(hits) > best_hits:
                    best_hits = len(hits)
                    best_cat = cat
                    matched_terms = [f"kw:{h.lower()}" for h in hits[:3]]
            conf = min(0.5 + 0.15 * best_hits, 0.90) if best_hits > 0 else 0.20
            if not matched_terms:
                matched_terms = [f"fallback:{self.fallback_label}"]
            results.append((best_cat, conf, matched_terms))
        return results
