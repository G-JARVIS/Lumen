"""Per-user, per-category robust z-score (median / MAD) anomaly detector."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from ml.models.anomaly.interface import (
    GLOBAL_CATEGORY_PRIORS_MINOR,
    AnomalyScore,
    AnomalyThresholds,
    AnomalyTxn,
    load_anomaly_thresholds,
    severity_from_score,
)


def category_median_and_mad(
    category: str,
    history: Sequence[AnomalyTxn],
    *,
    min_category_txns: int = 20,
) -> tuple[float, float, bool]:
    """Return (median_minor, mad_minor, low_confidence) for a user's category."""
    cat_amounts = [
        float(t.amount_minor)
        for t in history
        if t.txn_type == "expense" and t.category == category and t.amount_minor > 0
    ]
    if len(cat_amounts) < min_category_txns:
        prior_med, prior_mad = GLOBAL_CATEGORY_PRIORS_MINOR.get(
            category, GLOBAL_CATEGORY_PRIORS_MINOR["Others"]
        )
        # If user has some transactions, blend median for scale-awareness while keeping low_confidence=True
        if len(cat_amounts) >= 3:
            user_med = float(np.median(cat_amounts))
            mad = max(float(np.median(np.abs(np.asarray(cat_amounts) - user_med))) * 1.4826, 0.25 * user_med)
            return user_med, mad, True
        return prior_med, prior_mad, True

    arr = np.asarray(cat_amounts, dtype=float)
    med = float(np.median(arr))
    abs_dev = np.abs(arr - med)
    mad = float(np.median(abs_dev)) * 1.4826
    # Guard against zero MAD on constant series (e.g. fixed rent)
    mad = max(mad, 0.10 * med, 1.0)
    return med, mad, False


def merchant_or_category_median_and_mad(
    merchant_norm: str,
    category: str,
    history: Sequence[AnomalyTxn],
    *,
    min_merchant_txns: int = 5,
    min_category_txns: int = 20,
) -> tuple[float, float, bool, str]:
    """Return (median_minor, mad_minor, low_confidence, scope) using merchant baseline if >= N txns."""
    if merchant_norm:
        merch_amounts = [
            float(t.amount_minor)
            for t in history
            if t.txn_type == "expense"
            and t.merchant_norm == merchant_norm
            and t.amount_minor > 0
        ]
        if len(merch_amounts) >= min_merchant_txns:
            arr = np.asarray(merch_amounts, dtype=float)
            med = float(np.median(arr))
            mad = float(np.median(np.abs(arr - med))) * 1.4826
            mad = max(mad, 0.10 * med, 1.0)
            return med, mad, False, "merchant"

    med, mad, low_conf = category_median_and_mad(
        category, history, min_category_txns=min_category_txns
    )
    return med, mad, low_conf, "category"


class RobustZScoreDetector:
    """Method (a): Per-user per-category robust z-score using median and MAD."""

    def __init__(self, thresholds: AnomalyThresholds | None = None) -> None:
        self.model_name = "robust_zscore_mad"
        self._thresholds = thresholds or load_anomaly_thresholds()

    def score(
        self,
        target: AnomalyTxn,
        history: Sequence[AnomalyTxn],
    ) -> AnomalyScore:
        if target.txn_type != "expense" or target.amount_minor <= 0:
            return AnomalyScore(
                score=0.0,
                is_flagged=False,
                severity="low",
                anomaly_reason_type="normal",
                reasons=(),
                contributions={"robust_z": 0.0},
                low_confidence=False,
                config_version=self._thresholds.version,
            )

        med, mad, low_conf, scope = merchant_or_category_median_and_mad(
            target.merchant_norm,
            target.category,
            history,
            min_merchant_txns=self._thresholds.min_merchant_txns,
            min_category_txns=self._thresholds.cold_start_min_category_txns,
        )
        z = max(0.0, (float(target.amount_minor) - med) / max(mad, 1.0))
        ratio = float(target.amount_minor) / max(med, 1.0)
        flagged = z >= self._thresholds.zscore_threshold
        norm_score = min(1.0, z / max(self._thresholds.zscore_threshold * 1.5, 1.0))

        reasons: list[str] = []
        if flagged or ratio >= 2.5:
            suffix = " (low history)" if low_conf else ""
            label = target.merchant_norm if scope == "merchant" and target.merchant_norm else target.category
            reasons.append(f"{ratio:.1f}x your usual {label} spend{suffix}")

        return AnomalyScore(
            score=round(norm_score, 6),
            is_flagged=flagged,
            severity=severity_from_score(norm_score),
            anomaly_reason_type="amount_spike" if flagged else "normal",
            reasons=tuple(reasons),
            contributions={"robust_z": round(z, 4), "amount_ratio": round(ratio, 4)},
            low_confidence=low_conf,
            config_version=self._thresholds.version,
        )
