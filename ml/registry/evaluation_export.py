"""Evaluation file of one categoriser version: stored predictions and the training reference.

Written next to the production manifest as ``evaluations/<registry version>.json`` for every
registered version, promoted or not. The API computes calibration, the per-class table and the
confusion matrix from the stored predictions, and compares live traffic with the reference; it
needs neither MLflow nor the datasets.

* ``splits.validation``: the rows the confidence calibration was fitted on, so its calibration
  error is optimistic. ``splits.final_test``: the sealed test set, never used for fitting.
* ``reference``: histograms of what the model should see if every merchant were one it was trained
  on. Training texts are placed on the simulator's household timeline, exactly as a replay places
  held-out texts, so amounts, category mix, direction and recurrence are comparable. The training
  rows' own amounts are not used: the dataset generator draws them evenly up to 5,000 rupees as a
  placeholder, whatever the merchant. Public rows without an amount are bare merchant names, which
  no live transaction looks like, so their texts are left out.

No transaction text is written: only label indexes, confidences and histogram counts.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import numpy as np

from ml.data.replay import ReplayRow, generate_replay
from ml.models.categorizer.interface import (
    _BOILERPLATE_TOKENS,
    CategorizerThresholds,
    ConfidenceBand,
    assign_confidence_band,
    compute_unseen_score,
    is_ambiguous_merchant,
    load_ambiguous_merchants,
    load_categorizer_thresholds,
)
from ml.models.categorizer.tfidf_model import TfidfCategorizer

EVALUATION_SCHEMA = 1
BANDS: tuple[str, ...] = tuple(b.value for b in ConfidenceBand)
#: Confidences pile up at 1.0, so the bins are fixed rather than quantiles of the reference.
CONFIDENCE_EDGES: tuple[float, ...] = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.99)
NUMERIC_BINS = 10
#: Households in the reference: the app's default persona, 60 days each, spread over a year.
REFERENCE_PERSONA = "balanced"
REFERENCE_HOUSEHOLDS = 60
REFERENCE_DAYS = 60
REFERENCE_FIRST_DAY = date(2025, 1, 1)


@dataclass(frozen=True, slots=True)
class ScoredRows:
    labels: list[str]
    confidences: list[float]
    bands: list[str]


def train_vocab(model: TfidfCategorizer) -> frozenset[str]:
    """Same token set the API derives (``lumen_api.services.ml_service._extract_train_vocab``)."""
    vocab: set[str] = set()
    for name, vec in getattr(model.vectorizer, "transformer_list", []):
        if name == "word":
            vocab.update(
                tok
                for tok in getattr(vec, "vocabulary_", {})
                if isinstance(tok, str)
                and len(tok) >= 3
                and tok.isalpha()
                and tok not in _BOILERPLATE_TOKENS
            )
    return frozenset(vocab)


def score_rows(
    model: TfidfCategorizer,
    texts: Sequence[str],
    *,
    directions: Sequence[str] | None = None,
    thresholds: CategorizerThresholds | None = None,
) -> ScoredRows:
    """Predict as the API does for a new user: no overrides and no seen merchants. The evaluation
    datasets do not record a direction; the simulated timeline does."""
    cfg = thresholds or load_categorizer_thresholds()
    ambiguous = load_ambiguous_merchants()
    vocab = train_vocab(model)
    rows = [t.strip() for t in texts]
    labels: list[str] = []
    confidences: list[float] = []
    bands: list[str] = []
    predictions = model.predict_detailed(
        rows, directions=list(directions) if directions is not None else None
    )
    for text, p in zip(rows, predictions, strict=True):
        feats = p.top_features
        rule_hit = bool(feats and feats[0].startswith("rule:") and feats[0] != "rule:unmatched")
        band = assign_confidence_band(
            p.confidence,
            margin=p.margin,
            unseen_score=0.0 if rule_hit else compute_unseen_score(text, vocab),
            is_ambiguous=is_ambiguous_merchant(text, ambiguous),
            direction_conflict=p.direction_conflict,
            thresholds=cfg,
        )
        labels.append(p.label)
        confidences.append(float(p.confidence))
        bands.append(band.value)
    return ScoredRows(labels, confidences, bands)


def _split(scored: ScoredRows, truth: Sequence[str], labels: list[str]) -> dict[str, Any]:
    index = {label: i for i, label in enumerate(labels)}
    band_index = {band: i for i, band in enumerate(BANDS)}
    return {
        "rows": len(truth),
        "true": [index[t] for t in truth],
        "predicted": [index[p] for p in scored.labels],
        # Four decimals, as the API stores confidences (ten-thousandths, as integers).
        "confidence_bp": [round(c * 10_000) for c in scored.confidences],
        "band": [band_index[b] for b in scored.bands],
    }


def _quantile_edges(values: np.ndarray) -> list[int]:
    """Inner decile edges of the reference; repeated ones are dropped."""
    quantiles = np.quantile(values, np.linspace(0, 1, NUMERIC_BINS + 1)[1:-1])
    return sorted({round(float(q)) for q in quantiles})


def histogram(values: Sequence[float], edges: Sequence[float]) -> list[int]:
    """Counts per bin: bin ``i`` holds ``edges[i-1] <= value < edges[i]``."""
    idx = np.searchsorted(np.asarray(edges, dtype=float), np.asarray(values, float), side="right")
    return [int(n) for n in np.bincount(idx, minlength=len(edges) + 1)]


def build_reference(
    model: TfidfCategorizer,
    pool: Sequence[ReplayRow],
    labels: list[str],
    *,
    thresholds: CategorizerThresholds | None = None,
) -> dict[str, Any] | None:
    """Histograms of ``pool`` (training rows) on simulated households, overall and per band."""
    kept = [
        t
        for i in range(REFERENCE_HOUSEHOLDS)
        for t in generate_replay(
            pool,
            days=REFERENCE_DAYS,
            start_date=REFERENCE_FIRST_DAY + timedelta(days=i * 365 // REFERENCE_HOUSEHOLDS),
            seed=1_000 + i,
            persona=REFERENCE_PERSONA,
        )[0]
    ]
    if not kept:
        return None
    scored = score_rows(
        model,
        [t.description for t in kept],
        directions=[t.txn_type for t in kept],
        thresholds=thresholds,
    )
    lengths = np.array([len(t.description.strip()) for t in kept])
    amounts = np.array([t.amount_minor for t in kept])
    conf = np.array(scored.confidences)
    category = np.array(scored.labels)
    band = np.array(scored.bands)
    length_edges, amount_edges = _quantile_edges(lengths), _quantile_edges(amounts)

    def _counts(mask: np.ndarray) -> dict[str, list[int]]:
        return {
            "text_length": histogram(lengths[mask], length_edges),
            "amount_minor": histogram(amounts[mask], amount_edges),
            "category": [int((category[mask] == label).sum()) for label in labels],
            "confidence": histogram(conf[mask], CONFIDENCE_EDGES),
        }

    everything = np.ones(len(kept), dtype=bool)
    return {
        "source": "simulated household spending at merchants from the training data",
        "rows": len(kept),
        "households": REFERENCE_HOUSEHOLDS,
        "persona": REFERENCE_PERSONA,
        "training_rows_used": len(pool),
        "features": {
            "text_length": {"kind": "numeric", "edges": length_edges},
            "amount_minor": {"kind": "numeric", "edges": amount_edges},
            "category": {"kind": "categorical", "labels": labels},
            "confidence": {"kind": "numeric", "edges": list(CONFIDENCE_EDGES)},
        },
        "counts": {"all": _counts(everything), **{b: _counts(band == b) for b in BANDS}},
    }


def build_evaluation(
    model: TfidfCategorizer,
    *,
    splits: dict[str, tuple[Sequence[str], Sequence[str]]],
    reference_pool: Sequence[ReplayRow] | None,
    thresholds: CategorizerThresholds | None = None,
) -> dict[str, Any]:
    """Everything in the evaluation file that comes from the model and the data."""
    scored = {
        name: (score_rows(model, texts, thresholds=thresholds), truth)
        for name, (texts, truth) in splits.items()
    }
    names: set[str] = {str(c) for c in (model.classes_ if model.classes_ is not None else [])}
    for rows, truth in scored.values():
        names.update(truth)
        names.update(rows.labels)
    labels = sorted(names)
    return {
        "schema": EVALUATION_SCHEMA,
        "labels": labels,
        "bands": list(BANDS),
        "splits": {name: _split(rows, truth, labels) for name, (rows, truth) in scored.items()},
        "reference": (
            build_reference(model, reference_pool, labels, thresholds=thresholds)
            if reference_pool
            else None
        ),
    }
