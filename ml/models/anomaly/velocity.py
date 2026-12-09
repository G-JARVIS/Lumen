"""Velocity, burst, and habitual-hour deviation features and detector."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from ml.models.anomaly.interface import (
    AnomalyScore,
    AnomalyThresholds,
    AnomalyTxn,
    load_anomaly_thresholds,
    severity_from_score,
)
from ml.models.anomaly.zscore import category_median_and_mad


def compute_velocity_features(
    target: AnomalyTxn,
    history: Sequence[AnomalyTxn],
    *,
    min_category_txns: int = 20,
) -> dict[str, float]:
    """Compute 1h/24h transaction counts (merchant/category/wallet) and 1h amount sum ratio."""
    m_1h = 0
    c_1h = 0
    w_1h = 0
    m_24h = 0
    c_24h = 0
    w_24h = 0
    amt_sum_1h = float(target.amount_minor)

    for prev in reversed(history):
        if prev.txn_id == target.txn_id:
            continue
        delta_sec = (target.occurred_at - prev.occurred_at).total_seconds()
        if delta_sec < 0:
            continue
        if delta_sec > 86400.0:
            break
        same_m = bool(target.merchant_norm and prev.merchant_norm == target.merchant_norm)
        same_c = prev.category == target.category
        same_w = prev.wallet_type == target.wallet_type
        if same_m:
            m_24h += 1
        if same_c:
            c_24h += 1
        if same_w:
            w_24h += 1
        if delta_sec <= 3600.0:
            if same_m:
                m_1h += 1
            if same_c:
                c_1h += 1
            if same_w:
                w_1h += 1
            if same_m or same_w:
                amt_sum_1h += float(prev.amount_minor)

    cat_med, _, _ = category_median_and_mad(
        target.category, history, min_category_txns=min_category_txns
    )
    amt_sum_1h_ratio = amt_sum_1h / max(cat_med, 1.0)
    return {
        "txns_merchant_1h": float(m_1h + 1),
        "txns_category_1h": float(c_1h + 1),
        "txns_wallet_1h": float(w_1h + 1),
        "txns_merchant_24h": float(m_24h + 1),
        "txns_category_24h": float(c_24h + 1),
        "txns_wallet_24h": float(w_24h + 1),
        "amount_sum_1h_ratio": float(amt_sum_1h_ratio),
    }


def compute_hour_deviation(
    target: AnomalyTxn,
    history: Sequence[AnomalyTxn],
) -> float:
    """Return distance (0..1) of target hour from user's habitual 24-hour histogram."""
    if len(history) < 10:
        return 0.0
    counts = np.zeros(24, dtype=float)
    for t in history:
        counts[t.occurred_at.hour] += 1.0
    # Laplace-smoothed empirical hour probability
    probs = (counts + 0.25) / (float(len(history)) + 6.0)
    p_target = float(probs[target.occurred_at.hour])
    p_max = float(np.max(probs))
    return float(max(0.0, min(1.0, 1.0 - (p_target / max(p_max, 1e-9)))))


class VelocityBurstDetector:
    """Flags rapid bursts of transactions in a 1-hour window per merchant or wallet."""

    def __init__(self, thresholds: AnomalyThresholds | None = None) -> None:
        self.model_name = "velocity_burst"
        self._thresholds = thresholds or load_anomaly_thresholds()

    def score(
        self,
        target: AnomalyTxn,
        history: Sequence[AnomalyTxn],
    ) -> AnomalyScore:
        if target.txn_type != "expense":
            return AnomalyScore(
                score=0.0,
                is_flagged=False,
                severity="low",
                anomaly_reason_type="normal",
                reasons=(),
                contributions={"txns_merchant_1h": 0.0, "txns_wallet_1h": 0.0},
                low_confidence=False,
                config_version=self._thresholds.version,
            )

        vel = compute_velocity_features(
            target,
            history,
            min_category_txns=self._thresholds.cold_start_min_category_txns,
        )
        m_1h = vel["txns_merchant_1h"]
        w_1h = vel["txns_wallet_1h"]
        peak_1h = max(m_1h, 0.75 * w_1h)
        thr = self._thresholds.velocity_threshold
        flagged = peak_1h >= thr
        norm_score = min(1.0, max(0.0, (peak_1h - 1.0) / max(thr * 1.5, 1.0)))

        reasons: list[str] = []
        if flagged:
            count_int = int(round(max(m_1h, w_1h)))
            scope = target.merchant_norm or target.wallet_type
            reasons.append(f"Unusually many transactions: {count_int} in 60 minutes ({scope})")

        return AnomalyScore(
            score=round(norm_score, 6),
            is_flagged=flagged,
            severity=severity_from_score(norm_score),
            anomaly_reason_type="burst_small" if flagged else "normal",
            reasons=tuple(reasons),
            contributions={
                "txns_merchant_1h": vel["txns_merchant_1h"],
                "txns_wallet_1h": vel["txns_wallet_1h"],
                "amount_sum_1h_ratio": round(vel["amount_sum_1h_ratio"], 4),
            },
            low_confidence=False,
            config_version=self._thresholds.version,
        )
