"""Direction-aware label restriction for the text-only categorizer.

The categorizer reads only the narration, so it cannot tell a salary credit from a payment that
mentions "salary". The transaction's direction is known exactly at inference time, so the label
set is restricted by it:

- credit (money in): Income, Transfers, Investments, Others;
- debit (money out): every label except Income.

Calibrated probabilities are cut to the allowed labels and renormalised. When the model's
unrestricted top label is not allowed, the prediction is a *direction conflict*: the text looked
like something the direction rules out, so the review policy never auto-applies it.

This is a known limitation of a text-only model, handled at inference time. Direction should
become a training feature at the next retrain (see the categorizer model card).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np


class Direction(StrEnum):
    CREDIT = "credit"
    DEBIT = "debit"


CREDIT_LABELS: frozenset[str] = frozenset({"Income", "Transfers", "Investments", "Others"})
DEBIT_EXCLUDED: frozenset[str] = frozenset({"Income"})
#: Allowed label when nothing in the model's label set is allowed (never expected in practice).
FALLBACK_LABEL: dict[Direction, str] = {Direction.CREDIT: "Others", Direction.DEBIT: "Others"}
_TIE_BREAK = 1e-6


def as_direction(value: Direction | str | None) -> Direction | None:
    """Accept Direction, 'credit'/'debit', or the API's 'income'/'expense' transaction types."""
    if value is None:
        return None
    v = str(value).strip().lower()
    if v in ("credit", "income"):
        return Direction.CREDIT
    if v in ("debit", "expense"):
        return Direction.DEBIT
    raise ValueError(f"Unknown direction: {value!r}")


def is_allowed(label: str, direction: Direction | None) -> bool:
    if direction is None:
        return True
    if direction is Direction.CREDIT:
        return label in CREDIT_LABELS
    return label not in DEBIT_EXCLUDED


def allowed_mask(classes: Sequence[str] | np.ndarray, direction: Direction | None) -> np.ndarray:
    return np.array([is_allowed(str(c), direction) for c in classes], dtype=bool)


@dataclass(frozen=True, slots=True)
class DetailedPrediction:
    """One prediction with everything the review policy needs."""

    label: str
    confidence: float
    margin: float
    top_features: list[str] = field(default_factory=list)
    #: The label the model would have chosen without the direction restriction.
    unrestricted_label: str | None = None
    #: Probability mass the model put on the allowed labels before renormalising (1.0 if none).
    allowed_mass: float = 1.0
    direction: Direction | None = None

    @property
    def direction_conflict(self) -> bool:
        """The unrestricted choice was ruled out by the direction."""
        return self.unrestricted_label is not None and self.unrestricted_label != self.label

    def as_tuple(self) -> tuple[str, float, list[str]]:
        return (self.label, self.confidence, list(self.top_features))


@dataclass(frozen=True, slots=True)
class Restricted:
    probs: np.ndarray
    label_idx: int
    unrestricted_idx: int
    allowed_mass: float
    margin: float


def restrict_row(
    probs: np.ndarray, classes: Sequence[str] | np.ndarray, direction: Direction | None
) -> Restricted:
    """Zero the labels the direction rules out and renormalise over the rest."""
    row = np.asarray(probs, dtype=float)
    unrestricted_idx = int(np.argmax(row))
    mask = allowed_mask(classes, direction)
    allowed_mass = float(row[mask].sum())
    if direction is None or mask.all():
        out = row
    elif allowed_mass > 0.0:
        out = np.where(mask, row, 0.0) / allowed_mass
    else:
        # The model put no mass on any allowed label (isotonic calibration often gives exact
        # zeros): it has no opinion, so spread evenly (low confidence, never auto-applied) and
        # lean by a hair toward the neutral fallback so the label is Others, not whichever
        # allowed label sorts first.
        out = mask.astype(float) / max(int(mask.sum()), 1)
        names = [str(c) for c in classes]
        fallback = FALLBACK_LABEL[direction]
        if fallback in names and mask[names.index(fallback)]:
            out = out * (1.0 - _TIE_BREAK)
            out[names.index(fallback)] += _TIE_BREAK
    label_idx = int(np.argmax(out))
    ordered = np.sort(out)[::-1]
    margin = float(ordered[0] - ordered[1]) if len(ordered) >= 2 else float(ordered[0])
    return Restricted(
        probs=out,
        label_idx=label_idx,
        unrestricted_idx=unrestricted_idx,
        allowed_mass=allowed_mass,
        margin=max(0.0, min(1.0, margin)),
    )


def restrict_matrix(
    probs: np.ndarray,
    classes: Sequence[str] | np.ndarray,
    directions: Sequence[Direction | None],
) -> np.ndarray:
    """Row-wise restriction for evaluation (returns the renormalised probability matrix)."""
    return np.vstack(
        [restrict_row(probs[i], classes, directions[i]).probs for i in range(len(directions))]
    )
