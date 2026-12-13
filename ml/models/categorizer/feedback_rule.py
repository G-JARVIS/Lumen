"""Which user corrections a retrain may learn from (stdlib only: the API imports it too).

Single-tenant rule (ADR-0014): a merchant enters retraining once it has been corrected to the same
label at least K times. Its corrected transactions are then split: one part trains the candidate,
the other ("feedback validation") is held out so the gate in ``retrain.py`` can tell whether the
candidate learned from the corrections (ADR-0016).
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

#: Single-tenant rule (ADR-0014): a merchant enters retraining once it has been corrected to the
#: same label at least K times. Configurable; the validation gate still decides promotion.
DEFAULT_MIN_CORRECTIONS = 3
#: Distinct eligible merchants needed before a retrain is attempted. Five is the smallest number
#: of independent examples for which the exact test can pass at 0.05 (0.5 ** 5 = 0.031).
DEFAULT_MIN_MERCHANTS = 5
#: Expected share of each merchant's corrected transactions that is held out for the gate.
HOLDOUT_FRACTION = 1 / 3


@dataclass(frozen=True, slots=True)
class FeedbackRecord:
    """One active user correction (``user_id`` kept for provenance; the rule does not use it)."""

    user_id: str
    merchant_norm: str
    description: str
    user_label: str
    #: Provenance only. The split must not use it: a replay gives the same rows new ids.
    txn_id: str = ""


@dataclass(frozen=True, slots=True)
class HeldOutExample:
    """One distinct held-out text of a corrected merchant, and how many transactions have it."""

    merchant: str
    text: str
    label: str
    transactions: int
    #: The same text is also in the training part, so this example tests recall, not generalisation.
    seen_in_training: bool


@dataclass(frozen=True, slots=True)
class FeedbackSplit:
    merchants: dict[str, tuple[str, int]]
    train: list[tuple[str, str]]
    validation: list[HeldOutExample]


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


def _hash_unit(merchant: str, label: str, key: str) -> float:
    digest = hashlib.sha256(f"{merchant}\x1f{label}\x1f{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def split_validated_feedback(
    records: Sequence[FeedbackRecord],
    *,
    min_corrections: int = DEFAULT_MIN_CORRECTIONS,
    holdout_fraction: float = HOLDOUT_FRACTION,
) -> FeedbackSplit:
    """Split each eligible merchant's corrected transactions into training and held-out parts.

    The side is decided by a hash of the normalised merchant, the corrected label and the n-th
    occurrence of the text. Nothing in it belongs to one import, so the same corrections always give
    the same split, whatever their row order or transaction ids. A correction normally keeps its
    side as more arrive. A merchant with two or more corrections always has at least one on each
    side: hashing merchant and label alone would put all of them on one side.

    Held-out transactions with the same text are merged into one example: the model gives identical
    texts identical predictions, so counting them separately would fake evidence in the gate's test.
    """
    eligible = eligible_feedback_groups(records, min_corrections=min_corrections)
    by_merchant: dict[str, dict[str, str]] = {m: {} for m in eligible}  # occurrence key -> text
    repeats: dict[tuple[str, str], int] = defaultdict(int)
    for item in records:
        merchant = item.merchant_norm.strip().lower()
        group = eligible.get(merchant)
        text = (item.description or item.merchant_norm).strip()
        if group is None or item.user_label.strip() != group[0] or not text:
            continue
        repeats[(merchant, text)] += 1
        by_merchant[merchant][f"{text}#{repeats[(merchant, text)]}"] = text

    train: list[tuple[str, str]] = []
    validation: list[HeldOutExample] = []
    for merchant, texts in by_merchant.items():
        label = eligible[merchant][0]
        side = {k: _hash_unit(merchant, label, k) for k in texts}
        ranked = sorted(texts, key=lambda k: (side[k], k))
        cut = sum(side[k] < holdout_fraction for k in ranked)
        cut = min(max(cut, 1), len(ranked) - 1) if len(ranked) > 1 else 0
        train_texts = [texts[k] for k in ranked[cut:]]
        train.extend((text, label) for text in train_texts)
        held: dict[str, int] = defaultdict(int)
        for k in ranked[:cut]:
            held[texts[k]] += 1
        validation.extend(
            HeldOutExample(merchant, text, label, n, text in train_texts)
            for text, n in sorted(held.items())
        )
    return FeedbackSplit(merchants=eligible, train=train, validation=validation)
