"""Rules for monitoring the categoriser: distribution drift, calibration and accuracy.

Drift is the population stability index (PSI) between a live window and the training reference.
PSI is biased upwards on small samples: with no shift at all, a window of 40 rows can exceed the
usual 0.2. A point therefore counts as drift only when it passes the threshold *and* the value that
sampling noise alone would exceed once in a hundred times.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

PSI_WATCH = 0.1
PSI_DRIFT = 0.2
#: Below this many rows on either side no judgement is made.
MIN_DRIFT_ROWS = 30
#: Added to every bin of both histograms, so an empty bin is not an infinite shift.
_PSEUDO_COUNT = 0.5
_Z_99 = 2.3263478740408408
_Z_95 = 1.959963984540054

DRIFT_FEATURES = ("text_length", "amount_minor", "category", "confidence")
ALL_BANDS = "all"
CONFIDENCE_BANDS = ("auto_apply", "review", "suggest_only")


class DriftLevel(StrEnum):
    STABLE = "stable"
    WATCH = "watch"
    DRIFT = "drift"
    INSUFFICIENT = "insufficient_data"


class ModelStatus(StrEnum):
    """Headline state of one model on the Model Health page."""

    HEALTHY = "healthy"
    DRIFTING = "drifting"
    LIMITED_DATA = "limited_data"
    #: No drift check exists for this model.
    NOT_MONITORED = "not_monitored"
    #: The served model is not the one the manifest names, or there is no manifest.
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class PsiResult:
    psi: float
    #: 99th percentile of the PSI of two samples this size from one distribution.
    noise_limit: float


def _chi2_quantile_99(degrees: int) -> float:
    """Wilson-Hilferty approximation of the 99% chi-squared quantile."""
    k = 2 / (9 * degrees)
    return float(degrees * (1 - k + _Z_99 * math.sqrt(k)) ** 3)


def population_stability_index(reference: Sequence[int], live: Sequence[int]) -> PsiResult:
    """PSI between two histograms over the same bins; bins empty on both sides do not count."""
    if len(reference) != len(live):
        raise ValueError("the histograms must have the same bins")
    bins = [(r, x) for r, x in zip(reference, live, strict=True) if r or x]
    n_ref, n_live = sum(reference), sum(live)
    if n_ref == 0 or n_live == 0 or len(bins) < 2:
        return PsiResult(psi=0.0, noise_limit=0.0)
    total_ref = n_ref + _PSEUDO_COUNT * len(bins)
    total_live = n_live + _PSEUDO_COUNT * len(bins)
    psi = 0.0
    for r, x in bins:
        p = (r + _PSEUDO_COUNT) / total_ref
        q = (x + _PSEUDO_COUNT) / total_live
        psi += (q - p) * math.log(q / p)
    # Without a shift, PSI * n_ref * n_live / (n_ref + n_live) is about chi-squared distributed.
    noise = _chi2_quantile_99(len(bins) - 1) * (1 / n_ref + 1 / n_live)
    return PsiResult(psi=psi, noise_limit=noise)


def drift_level(result: PsiResult, *, reference_rows: int, live_rows: int) -> DriftLevel:
    if min(reference_rows, live_rows) < MIN_DRIFT_ROWS:
        return DriftLevel.INSUFFICIENT
    if result.psi <= result.noise_limit or result.psi < PSI_WATCH:
        return DriftLevel.STABLE
    return DriftLevel.DRIFT if result.psi >= PSI_DRIFT else DriftLevel.WATCH


def bin_index(value: float, edges: Sequence[float]) -> int:
    """Bin ``i`` holds ``edges[i-1] <= value < edges[i]`` (as ml/registry/evaluation_export.py)."""
    lo, hi = 0, len(edges)
    while lo < hi:
        mid = (lo + hi) // 2
        if value >= edges[mid]:
            lo = mid + 1
        else:
            hi = mid
    return lo


@dataclass(frozen=True, slots=True)
class ReferenceFeature:
    """How one feature is binned: inner edges for a number, the known labels for a category."""

    edges: tuple[float, ...] = ()
    labels: tuple[str, ...] = ()

    @property
    def bins(self) -> int:
        # A category the training data never had gets its own last bin.
        return len(self.labels) + 1 if self.labels else len(self.edges) + 1

    def bin_of(self, value: float | str) -> int:
        if self.labels:
            return self.labels.index(value) if value in self.labels else len(self.labels)
        return bin_index(float(value), self.edges)


@dataclass(frozen=True, slots=True)
class DriftReference:
    source: str
    rows: int
    features: Mapping[str, ReferenceFeature]
    #: band (or ``all``) -> feature -> counts per bin.
    counts: Mapping[str, Mapping[str, Sequence[int]]]


@dataclass(frozen=True, slots=True)
class PredictionSample:
    """What drift needs to know about one scored transaction. Never its text."""

    day: date
    text_length: int
    amount_minor: int
    category: str
    confidence: float
    band: str


@dataclass(frozen=True, slots=True)
class DriftPoint:
    """One feature in one band over one window, compared with the reference."""

    model_version: str
    feature: str
    band: str
    window_start: date
    window_end: date
    live_rows: int
    reference_rows: int
    psi: float
    noise_limit: float
    level: DriftLevel
    #: Live counts per reference bin.
    counts: tuple[int, ...]


def measure_drift(
    samples: Sequence[PredictionSample],
    reference: DriftReference,
    *,
    model_version: str,
    windows: Sequence[tuple[date, date]],
) -> list[DriftPoint]:
    """PSI of every feature, overall and per band, for each window (both ends inclusive).

    Windows without any row produce no point.
    """
    binned = [
        (
            s.day,
            s.band,
            {
                "text_length": reference.features["text_length"].bin_of(s.text_length),
                "amount_minor": reference.features["amount_minor"].bin_of(s.amount_minor),
                "category": reference.features["category"].bin_of(s.category),
                "confidence": reference.features["confidence"].bin_of(s.confidence),
            },
        )
        for s in samples
    ]
    points: list[DriftPoint] = []
    for start, end in windows:
        in_window = [(band, bins) for day, band, bins in binned if start <= day <= end]
        if not in_window:
            continue
        for band in (ALL_BANDS, *CONFIDENCE_BANDS):
            rows = [bins for b, bins in in_window if band in (ALL_BANDS, b)]
            for feature in DRIFT_FEATURES:
                spec = reference.features[feature]
                live = [0] * spec.bins
                for bins in rows:
                    live[bins[feature]] += 1
                ref = list(reference.counts[band][feature])
                ref += [0] * (spec.bins - len(ref))
                result = population_stability_index(ref, live)
                points.append(
                    DriftPoint(
                        model_version=model_version,
                        feature=feature,
                        band=band,
                        window_start=start,
                        window_end=end,
                        live_rows=len(rows),
                        reference_rows=sum(ref),
                        psi=result.psi,
                        noise_limit=result.noise_limit,
                        level=drift_level(result, reference_rows=sum(ref), live_rows=len(rows)),
                        counts=tuple(live),
                    )
                )
    return points


def drift_status(points: Sequence[DriftPoint]) -> ModelStatus:
    """Status from the newest window: drifting when any feature drifts over all bands together."""
    overall = [p for p in points if p.band == ALL_BANDS]
    if not overall:
        return ModelStatus.LIMITED_DATA
    newest = max(p.window_end for p in overall)
    levels = {p.level for p in overall if p.window_end == newest}
    if DriftLevel.DRIFT in levels:
        return ModelStatus.DRIFTING
    if levels == {DriftLevel.INSUFFICIENT}:
        return ModelStatus.LIMITED_DATA
    return ModelStatus.HEALTHY


def wilson_interval(correct: int, rows: int) -> tuple[float, float] | None:
    """95% interval for a proportion; None without rows."""
    if rows == 0:
        return None
    p = correct / rows
    z2 = _Z_95**2
    centre = (p + z2 / (2 * rows)) / (1 + z2 / rows)
    half = _Z_95 * math.sqrt(p * (1 - p) / rows + z2 / (4 * rows**2)) / (1 + z2 / rows)
    return max(0.0, centre - half), min(1.0, centre + half)


# --- Stored predictions -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StoredPredictions:
    """A version's predictions on one evaluation split, as label indexes."""

    labels: tuple[str, ...]
    true: tuple[int, ...]
    predicted: tuple[int, ...]
    confidence: tuple[float, ...]
    band: tuple[str, ...]

    @property
    def rows(self) -> int:
        return len(self.true)

    @property
    def correct(self) -> int:
        return sum(t == p for t, p in zip(self.true, self.predicted, strict=True))


@dataclass(frozen=True, slots=True)
class ReliabilityBin:
    lower: float
    upper: float
    rows: int
    mean_confidence: float
    accuracy: float


@dataclass(frozen=True, slots=True)
class Calibration:
    rows: int
    #: Expected calibration error: the row-weighted gap between confidence and accuracy.
    ece: float
    bins: tuple[ReliabilityBin, ...]


def calibration(predictions: StoredPredictions, *, n_bins: int = 10) -> Calibration:
    """Reliability curve and ECE over equal-width confidence bins (empty bins are left out)."""
    sums = [[0, 0.0, 0] for _ in range(n_bins)]
    for t, p, conf in zip(
        predictions.true, predictions.predicted, predictions.confidence, strict=True
    ):
        # (lower, upper], with 0 in the first bin: the same bins as the offline ECE.
        i = min(max(math.ceil(conf * n_bins - 1e-9) - 1, 0), n_bins - 1)
        sums[i][0] += 1
        sums[i][1] += conf
        sums[i][2] += int(t == p)
    bins = tuple(
        ReliabilityBin(
            lower=i / n_bins,
            upper=(i + 1) / n_bins,
            rows=int(n),
            mean_confidence=conf_sum / n,
            accuracy=correct / n,
        )
        for i, (n, conf_sum, correct) in enumerate(sums)
        if n
    )
    rows = predictions.rows
    ece = sum(b.rows / rows * abs(b.accuracy - b.mean_confidence) for b in bins) if rows else 0.0
    return Calibration(rows=rows, ece=ece, bins=bins)


@dataclass(frozen=True, slots=True)
class ClassMetrics:
    label: str
    support: int
    predicted: int
    #: None when the model never predicted the class.
    precision: float | None
    #: None when the split has no row of the class.
    recall: float | None
    f1: float | None


def confusion_matrix(predictions: StoredPredictions) -> list[list[int]]:
    """Counts with true labels as rows and predicted labels as columns."""
    size = len(predictions.labels)
    matrix = [[0] * size for _ in range(size)]
    for t, p in zip(predictions.true, predictions.predicted, strict=True):
        matrix[t][p] += 1
    return matrix


def class_metrics(labels: Sequence[str], matrix: Sequence[Sequence[int]]) -> list[ClassMetrics]:
    out: list[ClassMetrics] = []
    for i, label in enumerate(labels):
        hit, support = matrix[i][i], sum(matrix[i])
        predicted = sum(row[i] for row in matrix)
        out.append(
            ClassMetrics(
                label=label,
                support=support,
                predicted=predicted,
                precision=hit / predicted if predicted else None,
                recall=hit / support if support else None,
                f1=2 * hit / (support + predicted) if support + predicted else None,
            )
        )
    return out


# --- Online accuracy ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DailyAccuracy:
    """First predictions on replayed rows of one day, scored against their hidden labels."""

    day: date
    model_version: str
    band: str
    rows: int
    correct: int


@dataclass(frozen=True, slots=True)
class AccuracyPoint:
    period_start: date
    period_end: date
    band: str
    rows: int
    correct: int


def accuracy_over_time(days: Sequence[DailyAccuracy], *, period_days: int) -> list[AccuracyPoint]:
    """Sum daily counts into fixed periods (counted from a Monday), per band and for all bands."""
    epoch = date(1970, 1, 5)
    totals: dict[tuple[date, str], list[int]] = {}
    for d in days:
        start = date.fromordinal(d.day.toordinal() - (d.day - epoch).days % period_days)
        for band in (ALL_BANDS, d.band):
            bucket = totals.setdefault((start, band), [0, 0])
            bucket[0] += d.rows
            bucket[1] += d.correct
    return [
        AccuracyPoint(
            period_start=start,
            period_end=date.fromordinal(start.toordinal() + period_days - 1),
            band=band,
            rows=rows,
            correct=correct,
        )
        for (start, band), (rows, correct) in sorted(totals.items())
    ]


@dataclass(frozen=True, slots=True)
class ConfidenceCount:
    band: str
    bucket: int
    rows: int


@dataclass(frozen=True, slots=True)
class MonitoringScope:
    """Whose rows a report covers: one account, or every account together (operators only)."""

    user_id: UUID | None = None

    @property
    def key(self) -> str:
        return str(self.user_id) if self.user_id is not None else "all"


@dataclass(frozen=True, slots=True)
class DriftReport:
    points: list[DriftPoint] = field(default_factory=list)
    computed_at: datetime | None = None
