"""Deterministic rules layer for known merchants that bypasses ML."""

from __future__ import annotations

import re

from ml.models.categorizer.direction import DetailedPrediction, Direction, as_direction, is_allowed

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


# Rules that only apply to credits (money in). Refunds and cashback have no rule: the training
# data labels them Income, so they follow the model restricted to the credit labels.
CREDIT_RULES: tuple[tuple[str, str], ...] = (
    (r"\b(salary|sal\s*cr|payroll|stipend|sal)\b", "Income"),
    (r"\b(interest|int\.?\s*(cr|credit|pd|paid)|sb\s*int|dividend|div\s*cr)\b", "Income"),
)


class RulesCategorizer:
    """Deterministic regex/keyword rules for high-precision known merchants."""

    def __init__(
        self,
        rules: tuple[tuple[str, str], ...] = KNOWN_MERCHANT_RULES,
        fallback_label: str = "Others",
        credit_rules: tuple[tuple[str, str], ...] = CREDIT_RULES,
    ) -> None:
        self._compiled: list[tuple[re.Pattern[str], str]] = [
            (re.compile(pattern, re.IGNORECASE), category) for pattern, category in rules
        ]
        self._credit: list[tuple[re.Pattern[str], str]] = [
            (re.compile(pattern, re.IGNORECASE), category) for pattern, category in credit_rules
        ]
        self._fallback_label = fallback_label

    def match(
        self, text: str, direction: Direction | str | None = None
    ) -> tuple[str, float, list[str]] | None:
        """Return ``(label, 1.0, [rule_tag])`` for a rule the direction allows, else ``None``.

        Credits try the credit-only rules first. A merchant rule whose label the direction rules
        out (a refund from Swiggy is not Food & Dining spend) counts as unmatched.
        """
        d = as_direction(direction)
        # Older pickled instances predate the credit rules.
        credit = getattr(self, "_credit", None)
        if credit is None:
            credit = [(re.compile(p, re.IGNORECASE), c) for p, c in CREDIT_RULES]
        if d is Direction.CREDIT:
            for regex, category in credit:
                m = regex.search(text)
                if m:
                    return (category, 1.0, [f"rule:{m.group(0).lower()}"])
        for regex, category in self._compiled:
            m = regex.search(text)
            if m and is_allowed(category, d):
                return (category, 1.0, [f"rule:{m.group(0).lower()}"])
        return None

    def predict_detailed(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
        directions: list[Direction | str | None] | None = None,
    ) -> list[DetailedPrediction]:
        """Rules only; unmatched rows get the fallback label with 0.0 confidence and margin."""
        out: list[DetailedPrediction] = []
        for i, text in enumerate(texts):
            d = as_direction(directions[i]) if directions is not None else None
            hit = self.match(text, d)
            if hit is not None:
                out.append(DetailedPrediction(hit[0], 1.0, 1.0, hit[2], hit[0], 1.0, d))
            else:
                out.append(
                    DetailedPrediction(
                        self._fallback_label, 0.0, 0.0, ["rule:unmatched"], None, 1.0, d
                    )
                )
        return out

    def predict(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
        directions: list[Direction | str | None] | None = None,
    ) -> list[tuple[str, float, list[str]]]:
        """Predict using rules only; unmatched rows get fallback with 0.0 confidence."""
        return [p.as_tuple() for p in self.predict_detailed(texts, amounts, directions)]

    def coverage(self, texts: list[str]) -> float:
        """Return fraction of texts matched by the rules layer."""
        if not texts:
            return 0.0
        matched = sum(1 for t in texts if self.match(t) is not None)
        return matched / len(texts)
