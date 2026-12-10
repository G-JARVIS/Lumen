"""Common interface and confidence-band utilities for transaction categorizers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Protocol, runtime_checkable

import yaml
from ml.features.text import normalize_text

_ML_CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
DEFAULT_THRESHOLDS_PATH = _ML_CONFIG_DIR / "categorizer_thresholds.yaml"
DEFAULT_MAPPING_PATH = _ML_CONFIG_DIR / "mapping.yaml"

_BOILERPLATE_TOKENS: frozenset[str] = frozenset(
    {
        "upi",
        "pos",
        "imps",
        "neft",
        "rtgs",
        "ach",
        "cash",
        "txn",
        "transaction",
        "pvt",
        "ltd",
        "limited",
        "inc",
        "india",
        "corp",
        "store",
        "online",
        "express",
        "branch",
        "blr",
        "mumbai",
        "delhi",
        "hyderabad",
        "pune",
        "chennai",
        "okicici",
        "ybl",
        "paytm",
        "axl",
        "ibl",
        "okaxis",
        "p2a",
        "dr",
        "cr",
    }
)


class ConfidenceBand(StrEnum):
    """Confidence threshold bands for categorizer predictions."""

    AUTO_APPLY = "auto_apply"
    REVIEW = "review"
    SUGGEST_ONLY = "suggest_only"


@dataclass(frozen=True, slots=True)
class CategorizerThresholds:
    """Decision policy thresholds loaded from categorizer_thresholds.yaml."""

    version: str
    tuned_on: str
    auto_confidence_min: float
    auto_margin_min: float
    unseen_score_max: float
    require_ab_agreement: bool
    block_ambiguous_auto: bool
    suggest_floor: float
    target_auto_precision: float
    #: Never auto-apply when the direction ruled out the model's unrestricted top label.
    block_direction_conflict_auto: bool = True


@lru_cache(maxsize=4)
def load_categorizer_thresholds(
    path: Path | None = None,
) -> CategorizerThresholds:
    """Load categorizer decision thresholds from YAML config."""
    target = path or DEFAULT_THRESHOLDS_PATH
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    return CategorizerThresholds(
        version=str(raw["version"]),
        tuned_on=str(raw["tuned_on"]),
        auto_confidence_min=float(raw["auto_confidence_min"]),
        auto_margin_min=float(raw["auto_margin_min"]),
        unseen_score_max=float(raw["unseen_score_max"]),
        require_ab_agreement=bool(raw["require_ab_agreement"]),
        block_ambiguous_auto=bool(raw["block_ambiguous_auto"]),
        suggest_floor=float(raw["suggest_floor"]),
        target_auto_precision=float(raw["target_auto_precision"]),
        block_direction_conflict_auto=bool(raw.get("block_direction_conflict_auto", True)),
    )


@lru_cache(maxsize=4)
def load_ambiguous_merchants(path: Path | None = None) -> tuple[str, ...]:
    """Load ambiguous merchant names from mapping.yaml."""
    target = path or DEFAULT_MAPPING_PATH
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    items = raw.get("ambiguous_merchants", [])
    return tuple(str(item).strip().lower() for item in items if str(item).strip())


def content_tokens(text: str) -> list[str]:
    """Extract non-boilerplate alphabetic content tokens from a transaction narration."""
    norm = normalize_text(text)
    return [t for t in re.findall(r"[a-z]{3,}", norm) if t not in _BOILERPLATE_TOKENS]


def compute_unseen_score(text: str, seen_vocab: set[str] | frozenset[str]) -> float:
    """Return fraction of content tokens in text not present in seen_vocab (0.0 to 1.0)."""
    tokens = content_tokens(text)
    if not tokens:
        return 1.0
    seen_count = sum(1 for tok in tokens if tok in seen_vocab)
    return 1.0 - (seen_count / len(tokens))


def is_ambiguous_merchant(
    text: str,
    ambiguous_merchants: tuple[str, ...] | None = None,
) -> bool:
    """Return True if text matches any configured multi-category ambiguous merchant."""
    merchants = (
        ambiguous_merchants if ambiguous_merchants is not None else load_ambiguous_merchants()
    )
    if not merchants or not text:
        return False
    norm = normalize_text(text)
    pattern = re.compile(
        r"\b(" + "|".join(re.escape(m) for m in merchants) + r")\b",
        re.IGNORECASE,
    )
    return bool(pattern.search(norm) or pattern.search(text))


def assign_confidence_band(
    confidence: float,
    *,
    margin: float = 1.0,
    unseen_score: float = 0.0,
    is_ambiguous: bool = False,
    ab_disagree: bool = False,
    direction_conflict: bool = False,
    thresholds: CategorizerThresholds | None = None,
) -> ConfidenceBand:
    """Map calibrated confidence and review triggers to an action band."""
    cfg = thresholds or load_categorizer_thresholds()
    blocked_for_auto = (
        (cfg.block_ambiguous_auto and is_ambiguous)
        or (unseen_score > cfg.unseen_score_max)
        or (cfg.require_ab_agreement and ab_disagree)
        or (cfg.block_direction_conflict_auto and direction_conflict)
    )
    if (
        not blocked_for_auto
        and confidence >= cfg.auto_confidence_min
        and margin >= cfg.auto_margin_min
    ):
        return ConfidenceBand.AUTO_APPLY
    if confidence < cfg.suggest_floor:
        return ConfidenceBand.SUGGEST_ONLY
    return ConfidenceBand.REVIEW


@runtime_checkable
class Categorizer(Protocol):
    """Common interface for all transaction categorizers.

    Every implementation must return ``(label, confidence, top_features)``
    for each input transaction.
    """

    def predict(
        self,
        texts: list[str],
        amounts: list[int] | None = None,
    ) -> list[tuple[str, float, list[str]]]:
        """Predict category, calibrated confidence, and explanations.

        Implementations may also accept ``directions`` (credit/debit per row) to restrict the
        label set; see ``ml.models.categorizer.direction``.
        """
        ...
