"""Which user corrections a retrain may learn from (stdlib only: the API imports it too).

Single-tenant rule (ADR-0014): a merchant enters retraining once it has been corrected to the same
label at least K times. The validation gate in ``retrain.py`` still decides whether the retrained
model is promoted.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

#: Single-tenant rule (ADR-0014): a merchant enters retraining once it has been corrected to the
#: same label at least K times. Configurable; the validation gate still decides promotion.
DEFAULT_MIN_CORRECTIONS = 3


@dataclass(frozen=True, slots=True)
class FeedbackRecord:
    """One active user correction (``user_id`` kept for provenance; the rule does not use it)."""

    user_id: str
    merchant_norm: str
    description: str
    user_label: str


def eligible_feedback_groups(
    records: Sequence[FeedbackRecord],
    *,
    min_corrections: int = DEFAULT_MIN_CORRECTIONS,
) -> dict[str, tuple[str, int]]:
    """merchant -> (label, corrections) for merchants corrected to one label >= K times.

    If a merchant reaches K for more than one label, the label with the most corrections wins;
    a tie is ambiguous and the merchant is left out.
    """
    if min_corrections < 1:
        raise ValueError("min_corrections must be >= 1")
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for rec in records:
        merchant = rec.merchant_norm.strip().lower()
        label = rec.user_label.strip()
        if merchant and label:
            counts[merchant][label] += 1
    eligible: dict[str, tuple[str, int]] = {}
    for merchant, by_label in counts.items():
        qualifying = sorted(
            ((n, lbl) for lbl, n in by_label.items() if n >= min_corrections), reverse=True
        )
        if not qualifying or (len(qualifying) > 1 and qualifying[0][0] == qualifying[1][0]):
            continue
        n, label = qualifying[0]
        eligible[merchant] = (label, n)
    return dict(sorted(eligible.items()))


def filter_validated_feedback(
    records: Sequence[FeedbackRecord],
    *,
    min_corrections: int = DEFAULT_MIN_CORRECTIONS,
) -> list[tuple[str, str]]:
    """(text, label) training pairs from the corrections of eligible merchants."""
    eligible = eligible_feedback_groups(records, min_corrections=min_corrections)
    validated: list[tuple[str, str]] = []
    for item in records:
        merchant = item.merchant_norm.strip().lower()
        group = eligible.get(merchant)
        if group is None or item.user_label.strip() != group[0]:
            continue
        text = (item.description or item.merchant_norm).strip()
        if text:
            validated.append((text, group[0]))
    return validated
