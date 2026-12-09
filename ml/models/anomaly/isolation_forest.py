"""Isolation Forest anomaly detector on engineered behavioural features."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest

from ml.models.anomaly.interface import (
    AnomalyScore,
    AnomalyThresholds,
    AnomalyTxn,
    load_anomaly_thresholds,
    severity_from_score,
)
from ml.models.anomaly.rules import DuplicateChargeDetector  # noqa: F401
from ml.models.anomaly.velocity import compute_hour_deviation, compute_velocity_features
from ml.models.anomaly.zscore import amount_baseline_is_reliable, category_median_and_mad

_WALLET_CODES: dict[str, float] = {
    "upi": 0.0,
    "bank": 1.0,
    "credit_card": 2.0,
    "cash": 3.0,
    "savings": 4.0,
}

_CATEGORY_CODES: dict[str, float] = {
    "Food & Dining": 0.0,
    "Groceries": 1.0,
    "Transport": 2.0,
    "Shopping": 3.0,
    "Bills & Utilities": 4.0,
    "Entertainment": 5.0,
    "Health": 6.0,
    "Education": 7.0,
    "Travel": 8.0,
    "Investments": 9.0,
    "Rent": 10.0,
    "Others": 11.0,
}

FEATURE_NAMES: tuple[str, ...] = (
    "log_amount_ratio",
    "hour_of_day",
    "hour_deviation",
    "day_of_week",
    "merchant_novelty",
    "days_since_last_similar",
    "txns_merchant_1h",
    "txns_wallet_24h",
    "log_amount_sum_1h_ratio",
    "wallet_type_code",
    "category_code",
)


def extract_features(
    target: AnomalyTxn,
    history: Sequence[AnomalyTxn],
    *,
    min_category_txns: int = 20,
) -> tuple[np.ndarray, bool, float, float]:
    """Build scale-invariant behavioural + velocity + hour-deviation feature vector."""
    cat_med, _mad, low_conf = category_median_and_mad(
        target.category, history, min_category_txns=min_category_txns
    )
    ratio = float(target.amount_minor) / max(cat_med, 1.0)
    log_ratio = float(np.log1p(ratio))

    hour = float(target.occurred_at.hour)
    hour_dev = compute_hour_deviation(target, history)
    dow = float(target.occurred_at.weekday())

    seen_merchants = {t.merchant_norm for t in history if t.merchant_norm}
    novelty = 1.0 if (target.merchant_norm and target.merchant_norm not in seen_merchants) else 0.0

    days_since = 30.0
    for prev in reversed(history):
        if prev.category == target.category or (
            target.merchant_norm and prev.merchant_norm == target.merchant_norm
        ):
            delta_days = (target.occurred_at - prev.occurred_at).total_seconds() / 86400.0
            if delta_days >= 0:
                days_since = min(90.0, delta_days)
                break

    vel = compute_velocity_features(target, history, min_category_txns=min_category_txns)
    w_code = _WALLET_CODES.get(target.wallet_type, 0.0)
    c_code = _CATEGORY_CODES.get(target.category, 11.0)
    vec = np.asarray(
        [
            log_ratio,
            hour,
            hour_dev,
            dow,
            novelty,
            days_since,
            vel["txns_merchant_1h"],
            vel["txns_wallet_24h"],
            float(np.log1p(vel["amount_sum_1h_ratio"])),
            w_code,
            c_code,
        ],
        dtype=float,
    )
    return vec, low_conf, ratio, hour_dev


class IsolationForestDetector:
    """Method (b): Isolation Forest on engineered user-behavioural features."""

    def __init__(
        self,
        *,
        thresholds: AnomalyThresholds | None = None,
        n_estimators: int = 120,
        random_state: int = 42,
    ) -> None:
        self.model_name = "isolation_forest"
        self._thresholds = thresholds or load_anomaly_thresholds()
        self._forest = IsolationForest(
            n_estimators=n_estimators,
            contamination="auto",
            random_state=random_state,
            n_jobs=1,
        )
        self._feat_mean: np.ndarray | None = None
        self._feat_std: np.ndarray | None = None
        self._fitted = False

    def fit(self, feature_matrix: np.ndarray) -> IsolationForestDetector:
        """Fit Isolation Forest on normal-only engineered feature vectors."""
        self._forest.fit(feature_matrix)
        self._feat_mean = np.mean(feature_matrix, axis=0)
        self._feat_std = np.maximum(np.std(feature_matrix, axis=0), 1e-3)
        self._fitted = True
        return self

    def score(
        self,
        target: AnomalyTxn,
        history: Sequence[AnomalyTxn],
    ) -> AnomalyScore:
        if not self._fitted:
            raise RuntimeError("IsolationForestDetector must be fitted before calling score().")

        vec, low_conf, ratio, hour_dev = extract_features(
            target,
            history,
            min_category_txns=self._thresholds.cold_start_min_category_txns,
        )
        raw_df = float(self._forest.decision_function(vec.reshape(1, -1))[0])
        # Map -decision_function to (0, 1): negative decision_function -> > 0.5
        prob_score = float(1.0 / (1.0 + np.exp(4.0 * raw_df)))
        flagged = prob_score >= self._thresholds.isolation_forest_threshold

        assert self._feat_mean is not None and self._feat_std is not None
        z_devs = (vec - self._feat_mean) / self._feat_std
        contributions = {
            name: round(float(val), 4) for name, val in zip(FEATURE_NAMES, z_devs, strict=True)
        }

        baseline_ok = amount_baseline_is_reliable(target.category, low_conf)
        reasons: list[str] = []
        if ratio >= 2.5 and baseline_ok:
            reasons.append(f"{ratio:.1f}x your usual {target.category} spend")
        if vec[4] >= 0.5:
            reasons.append("first time at this merchant")
        if hour_dev >= 0.80 or (1 <= int(vec[1]) <= 4):
            reasons.append(f"unusual hour for you ({target.occurred_at.strftime('%H:%M')})")
        if vec[6] >= 3.0:
            reasons.append(f"Unusually many transactions: {int(vec[6])} in 60 minutes")
        if not reasons:
            flagged = False

        reason_type = "normal"
        if flagged:
            if vec[4] >= 0.5 and ratio >= 2.5:
                reason_type = "new_merchant_large"
            elif vec[6] >= 3.0:
                reason_type = "burst_small"
            elif hour_dev >= 0.80 or (1 <= int(vec[1]) <= 4):
                reason_type = "odd_hour"
            elif baseline_ok:
                reason_type = "amount_spike"
            else:
                # No amount-spike alerts against an "Others" / below-minimum-history baseline
                flagged = False

        return AnomalyScore(
            score=round(prob_score, 6),
            is_flagged=flagged,
            severity=severity_from_score(prob_score),
            anomaly_reason_type=reason_type,
            reasons=tuple(reasons),
            contributions=contributions,
            low_confidence=low_conf,
            config_version=self._thresholds.version,
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: Path) -> IsolationForestDetector:
        obj = joblib.load(path)
        if not isinstance(obj, cls):
            raise TypeError(f"{path} does not contain an {cls.__name__} (got {type(obj).__name__})")
        return obj
