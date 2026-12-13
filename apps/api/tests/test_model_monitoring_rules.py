"""Drift, calibration and accuracy rules on synthetic data (domain/model_monitoring.py)."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

from lumen_api.domain.model_monitoring import (
    DailyAccuracy,
    DriftLevel,
    DriftReference,
    ModelStatus,
    PredictionSample,
    ReferenceFeature,
    StoredPredictions,
    accuracy_over_time,
    bin_index,
    calibration,
    class_metrics,
    confusion_matrix,
    drift_level,
    drift_status,
    measure_drift,
    population_stability_index,
    wilson_interval,
)

CATEGORIES = ("Food & Dining", "Groceries", "Transport", "Others")
TODAY = date(2026, 12, 13)
WINDOW = (TODAY - timedelta(days=29), TODAY)


def _sample(
    rng: random.Random,
    *,
    day: date = TODAY,
    length: float = 35,
    weights: tuple[int, ...] = (4, 3, 2, 1),
) -> PredictionSample:
    confidence = rng.betavariate(8, 2)
    band = "auto_apply" if confidence >= 0.8 else "review" if confidence >= 0.55 else "suggest_only"
    return PredictionSample(
        day=day,
        text_length=max(1, round(rng.gauss(length, 8))),
        amount_minor=round(rng.lognormvariate(11, 1)),
        category=rng.choices(CATEGORIES, weights)[0],
        confidence=confidence,
        band=band,
    )


def _reference(rng: random.Random, rows: int = 5000) -> DriftReference:
    samples = [_sample(rng) for _ in range(rows)]
    lengths = sorted(s.text_length for s in samples)
    amounts = sorted(s.amount_minor for s in samples)
    features = {
        "text_length": ReferenceFeature(
            edges=tuple(sorted({float(lengths[rows * i // 10]) for i in range(1, 10)}))
        ),
        "amount_minor": ReferenceFeature(
            edges=tuple(float(amounts[rows * i // 10]) for i in range(1, 10))
        ),
        "category": ReferenceFeature(labels=CATEGORIES),
        "confidence": ReferenceFeature(edges=tuple(i / 10 for i in range(1, 10))),
    }
    counts: dict[str, dict[str, list[int]]] = {}
    for band in ("all", "auto_apply", "review", "suggest_only"):
        rows_in_band = [s for s in samples if band in ("all", s.band)]
        counts[band] = {}
        for name, spec in features.items():
            histogram = [0] * spec.bins
            for s in rows_in_band:
                histogram[spec.bin_of(getattr(s, name))] += 1
            # The trainer writes one count per known label; "unknown" is the API's extra bin.
            counts[band][name] = histogram[: len(spec.labels)] if spec.labels else histogram
    return DriftReference(source="synthetic", rows=rows, features=features, counts=counts)


def test_the_same_distribution_is_stable_and_healthy() -> None:
    rng = random.Random(1)
    reference = _reference(rng)
    points = measure_drift(
        [_sample(rng) for _ in range(400)], reference, model_version="v", windows=[WINDOW]
    )
    assert {p.level for p in points if p.band == "all"} == {DriftLevel.STABLE}
    assert drift_status(points) is ModelStatus.HEALTHY


def test_a_mild_shift_is_watched_but_does_not_change_the_status() -> None:
    rng = random.Random(2)
    reference = _reference(rng)
    samples = [_sample(rng, length=38) for _ in range(2000)]
    points = measure_drift(samples, reference, model_version="v", windows=[WINDOW])
    by_feature = {p.feature: p for p in points if p.band == "all"}
    assert 0.1 <= by_feature["text_length"].psi < 0.2
    assert by_feature["text_length"].level is DriftLevel.WATCH
    assert by_feature["amount_minor"].level is DriftLevel.STABLE
    assert drift_status(points) is ModelStatus.HEALTHY


def test_a_strong_shift_is_drift_only_in_the_features_that_moved() -> None:
    rng = random.Random(3)
    reference = _reference(rng)
    samples = [_sample(rng, length=55, weights=(1, 1, 1, 12)) for _ in range(400)]
    points = measure_drift(samples, reference, model_version="v", windows=[WINDOW])
    levels = {p.feature: p.level for p in points if p.band == "all"}
    assert levels["text_length"] is levels["category"] is DriftLevel.DRIFT
    assert levels["amount_minor"] is levels["confidence"] is DriftLevel.STABLE
    assert drift_status(points) is ModelStatus.DRIFTING


def test_small_samples_rarely_raise_a_false_alarm_although_their_psi_passes_the_threshold() -> None:
    rng = random.Random(4)
    reference = _reference(rng)
    over_threshold = alarms = total = 0
    for _ in range(150):
        points = measure_drift(
            [_sample(rng) for _ in range(40)], reference, model_version="v", windows=[WINDOW]
        )
        for p in (p for p in points if p.band == "all"):
            total += 1
            over_threshold += p.psi >= 0.2
            alarms += p.level is DriftLevel.DRIFT
    assert over_threshold / total > 0.1  # what a bare 0.2 threshold would have reported
    assert alarms / total < 0.02


def test_too_few_rows_give_no_verdict() -> None:
    rng = random.Random(5)
    reference = _reference(rng)
    points = measure_drift(
        [_sample(rng, length=80) for _ in range(29)], reference, model_version="v", windows=[WINDOW]
    )
    assert {p.level for p in points} == {DriftLevel.INSUFFICIENT}
    assert drift_status(points) is ModelStatus.LIMITED_DATA
    assert drift_status([]) is ModelStatus.LIMITED_DATA


def test_windows_split_by_day_and_status_follows_the_newest() -> None:
    rng = random.Random(6)
    reference = _reference(rng)
    earlier = (WINDOW[0] - timedelta(days=60), WINDOW[0] - timedelta(days=31))
    empty = (WINDOW[0] - timedelta(days=400), WINDOW[0] - timedelta(days=371))
    samples = [_sample(rng, day=earlier[1], length=60) for _ in range(300)]
    samples += [_sample(rng) for _ in range(300)]
    points = measure_drift(samples, reference, model_version="v", windows=[empty, earlier, WINDOW])
    assert {p.window_end for p in points} == {earlier[1], WINDOW[1]}
    old = next(p for p in points if p.feature == "text_length" and p.window_end == earlier[1])
    assert old.level is DriftLevel.DRIFT and old.live_rows == 300
    assert drift_status(points) is ModelStatus.HEALTHY


def test_bands_add_up_and_a_label_outside_the_reference_has_its_own_bin() -> None:
    rng = random.Random(7)
    reference = _reference(rng)
    samples = [_sample(rng) for _ in range(200)]
    samples.append(PredictionSample(TODAY, 10, 100, "Pets", 0.99, "auto_apply"))
    points = measure_drift(samples, reference, model_version="v", windows=[WINDOW])
    category = {p.band: p.counts for p in points if p.feature == "category"}
    assert category["all"][-1] == 1 and len(category["all"]) == len(CATEGORIES) + 1
    per_band = (category["auto_apply"], category["review"], category["suggest_only"])
    assert category["all"] == tuple(sum(c) for c in zip(*per_band, strict=True))


def test_psi_edge_cases() -> None:
    assert population_stability_index([5, 5], [0, 0]).psi == 0
    assert population_stability_index([100, 0], [50, 0]).psi == 0
    with pytest.raises(ValueError, match="same bins"):
        population_stability_index([1], [1, 2])
    same = population_stability_index([100, 100], [50, 50])
    assert same.psi == pytest.approx(0, abs=1e-9)
    assert drift_level(same, reference_rows=200, live_rows=100) is DriftLevel.STABLE
    # Offline and online bins agree: an edge belongs to the bin above it.
    assert [bin_index(v, (10, 20)) for v in (0, 9.99, 10, 19, 20, 500)] == [0, 0, 1, 1, 2, 2]


def test_calibration_error_is_the_weighted_gap() -> None:
    # Ten rows at 0.95 of which 9 are right, ten at 0.55 of which 8 are right.
    predictions = StoredPredictions(
        labels=("a", "b"),
        true=(0,) * 20,
        predicted=(0,) * 9 + (1,) + (0,) * 8 + (1,) * 2,
        confidence=(0.95,) * 10 + (0.55,) * 10,
        band=("auto_apply",) * 20,
    )
    result = calibration(predictions)
    assert [(b.lower, b.upper, b.rows, b.accuracy) for b in result.bins] == [
        (0.5, 0.6, 10, 0.8),
        (0.9, 1.0, 10, 0.9),
    ]
    assert result.ece == pytest.approx(0.5 * 0.05 + 0.5 * 0.25)
    empty = StoredPredictions(("a",), (), (), (), ())
    assert calibration(empty).ece == 0 and calibration(empty).bins == ()


def test_a_confidence_on_a_bin_edge_belongs_to_the_lower_bin() -> None:
    edge = StoredPredictions(("a",), (0,) * 4, (0,) * 4, (0.0, 0.3, 0.7, 1.0), ("review",) * 4)
    assert [round(b.upper, 1) for b in calibration(edge).bins] == [0.1, 0.3, 0.7, 1.0]


def test_confusion_and_per_class_metrics() -> None:
    predictions = StoredPredictions(
        labels=("a", "b", "c"),
        true=(0, 0, 0, 1),
        predicted=(0, 0, 1, 1),
        confidence=(0.9,) * 4,
        band=("auto_apply",) * 4,
    )
    matrix = confusion_matrix(predictions)
    assert matrix == [[2, 1, 0], [0, 1, 0], [0, 0, 0]]
    a, b, c = class_metrics(predictions.labels, matrix)
    assert (a.precision, a.recall, a.support) == (1.0, pytest.approx(2 / 3), 3)
    assert (b.precision, b.recall) == (0.5, 1.0)
    assert (c.precision, c.recall, c.f1) == (None, None, None)


def test_accuracy_periods_start_on_mondays_and_sum_the_bands() -> None:
    monday = date(2026, 11, 30)
    days = [
        DailyAccuracy(monday + timedelta(days=d), "v", band, 10, ok)
        for d, band, ok in ((0, "auto_apply", 9), (13, "review", 5), (14, "review", 6))
    ]
    points = accuracy_over_time(days, period_days=14)
    assert {p.period_start.isoweekday() for p in points} == {1}
    assert sum(p.rows for p in points if p.band == "all") == 30
    for start in {p.period_start for p in points}:
        mine = [p for p in points if p.period_start == start]
        whole = next(p for p in mine if p.band == "all")
        assert whole.correct == sum(p.correct for p in mine if p.band != "all")


def test_wilson_interval_matches_the_published_anomaly_recall() -> None:
    low, high = wilson_interval(90, 158) or (0, 0)
    assert (round(low, 3), round(high, 3)) == (0.492, 0.644)
    assert wilson_interval(0, 0) is None
