"""Deterministic rules layer for known merchants that bypasses ML."""

from __future__ import annotations

import re

# Known merchant keyword -> category mapping.
# Ordered by specificity; matched against lowercased normalized text.
KNOWN_MERCHANT_RULES: tuple[tuple[str, str], ...] = (
    # Groceries
    (
        r"\b(zepto|kiranakart|blinkit|grofers|bigbasket|instamart|dmart|jiomart|natures basket)\b",
        "Groceries",
    ),
    # Food & Dining
    (
        r"\b(swiggy|zomato|mcdonalds|kfc|dominos|pizzahut|starbucks|chaayos|haldiram|barbeque)\b",
        "Food & Dining",
    ),
    # Transport (local commute & fuel)
    (r"\b(uber|ola|rapido|metro|bmrc|dmrc|fastag|indianoil|bharatpetro|hpcl)\b", "Transport"),
    # Travel (intercity rail, bus, flights & hotels)
    (r"\b(irctc|redbus|indigo|makemytrip|goibibo|cleartrip)\b", "Travel"),
    # Utilities & Telecom
    (
        r"\b(airtel|jio|vodafone|vi\s|bsnl|bescom|tatapower|adani\s*elec|mahavitaran|indane|hp\s*gas)\b",
        "Bills & Utilities",
    ),
    # Entertainment & Subscriptions
    (
        r"\b(netflix|spotify|hotstar|prime\s*video|bookmyshow|pvr|inox|youtube\s*prem)\b",
        "Entertainment",
    ),
    # Shopping (excluding ambiguous multi-category marketplaces like amazon/flipkart)
    (r"\b(myntra|ajio|nykaa|meesho|croma|reliance\s*digital|decathlon)\b", "Shopping"),
    # Healthcare
    (r"\b(apollo|pharmeasy|1mg|netmeds|practo|medplus|thyrocare|lal\s*path)\b", "Health"),
)


class RulesCategorizer:
    """Deterministic regex/keyword rules for high-precision known merchants."""

    def __init__(
        self,
        rules: tuple[tuple[str, str], ...] = KNOWN_MERCHANT_RULES,
        fallback_label: str = "Others",
    ) -> None:
        self._compiled: list[tuple[re.Pattern[str], str]] = [
            (re.compile(pattern, re.IGNORECASE), category) for pattern, category in rules
        ]
        self._fallback_label = fallback_label

    def match(self, text: str) -> tuple[str, float, list[str]] | None:
        """Return ``(label, 1.0, [rule_tag])`` if a known merchant matches, else ``None``."""
        for regex, category in self._compiled:
            m = regex.search(text)
            if m:
                return (category, 1.0, [f"rule:{m.group(0).lower()}"])
        return None

    def predict(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
    ) -> list[tuple[str, float, list[str]]]:
        """Predict using rules only; unmatched rows get fallback with 0.0 confidence."""
        results: list[tuple[str, float, list[str]]] = []
        for text in texts:
            hit = self.match(text)
            if hit is not None:
                results.append(hit)
            else:
                results.append((self._fallback_label, 0.0, ["rule:unmatched"]))
        return results

    def coverage(self, texts: list[str]) -> float:
        """Return fraction of texts matched by the rules layer."""
        if not texts:
            return 0.0
        matched = sum(1 for t in texts if self.match(t) is not None)
        return matched / len(texts)
