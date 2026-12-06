"""Deterministic duplicate charge detector."""

from __future__ import annotations

from collections.abc import Sequence

from ml.models.anomaly.interface import (
    AnomalyScore,
    AnomalyThresholds,
    AnomalyTxn,
    load_anomaly_thresholds,
)


class DuplicateChargeDetector:
    """Method (c): Flags identical merchant_norm + amount_minor within a short window."""

    def __init__(self, thresholds: AnomalyThresholds | None = None) -> None:
        self.model_name = "duplicate_charge_rule"
        self._thresholds = thresholds or load_anomaly_thresholds()

    def score(
        self,
        target: AnomalyTxn,
        history: Sequence[AnomalyTxn],
    ) -> AnomalyScore:
        if target.txn_type != "expense" or not target.merchant_norm:
            return AnomalyScore(
                score=0.0,
                is_flagged=False,
                severity="low",
                anomaly_reason_type="normal",
                reasons=(),
                contributions={"duplicate_match": 0.0},
                low_confidence=False,
                config_version=self._thresholds.version,
            )

        window_sec = self._thresholds.duplicate_window_minutes * 60
        for prev in reversed(history):
            if prev.txn_id == target.txn_id:
                continue
            delta_sec = (target.occurred_at - prev.occurred_at).total_seconds()
            if (
                0 <= delta_sec <= window_sec
                and prev.merchant_norm == target.merchant_norm
                and prev.amount_minor == target.amount_minor
            ):
                mins = max(1, int(round(delta_sec / 60.0)))
                rupees = target.amount_minor / 100.0
                return AnomalyScore(
                    score=1.0,
                    is_flagged=True,
                    severity="high",
                    anomaly_reason_type="duplicate_charge",
                    reasons=(
                        f"Duplicate charge of ₹{rupees:,.0f} at {target.merchant_norm} within {mins} min",
                    ),
                    contributions={"duplicate_match": 1.0, "delta_minutes": float(mins)},
                    low_confidence=False,
                    config_version=self._thresholds.version,
                )

        return AnomalyScore(
            score=0.0,
            is_flagged=False,
            severity="low",
            anomaly_reason_type="normal",
            reasons=(),
            contributions={"duplicate_match": 0.0},
            low_confidence=False,
            config_version=self._thresholds.version,
        )
