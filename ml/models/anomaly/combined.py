"""Union anomaly detector combining Z-Score, Isolation Forest, Duplicate Rule, and Velocity."""

from __future__ import annotations

from collections.abc import Sequence

from ml.models.anomaly.interface import (
    AnomalyScore,
    AnomalyThresholds,
    AnomalyTxn,
    load_anomaly_thresholds,
    severity_from_score,
)
from ml.models.anomaly.isolation_forest import IsolationForestDetector
from ml.models.anomaly.rules import DuplicateChargeDetector
from ml.models.anomaly.velocity import VelocityBurstDetector
from ml.models.anomaly.zscore import RobustZScoreDetector


class CombinedAnomalyDetector:
    """Method (d): Union of component detectors ranked by calibrated severity.

    Each component (RobustZScore, IsolationForest, DuplicateChargeRule, VelocityBurst)
    flags using its own validation-tuned threshold. The union flags a transaction if
    ANY component flags it, and ranks flags by calibrated severity
    ``max(component_score / component_threshold)``.
    """

    def __init__(
        self,
        *,
        zscore_detector: RobustZScoreDetector,
        iforest_detector: IsolationForestDetector,
        duplicate_detector: DuplicateChargeDetector | None = None,
        velocity_detector: VelocityBurstDetector | None = None,
        thresholds: AnomalyThresholds | None = None,
    ) -> None:
        self.model_name = "combined_union"
        self._z = zscore_detector
        self._if = iforest_detector
        self._dup = duplicate_detector or DuplicateChargeDetector(thresholds=thresholds)
        self._vel = velocity_detector or VelocityBurstDetector(thresholds=thresholds)
        self._thresholds = thresholds or load_anomaly_thresholds()

    def score(
        self,
        target: AnomalyTxn,
        history: Sequence[AnomalyTxn],
    ) -> AnomalyScore:
        dup_res = self._dup.score(target, history)
        z_res = self._z.score(target, history)
        if_res = self._if.score(target, history)
        vel_res = self._vel.score(target, history)

        flagged = dup_res.is_flagged or z_res.is_flagged or if_res.is_flagged or vel_res.is_flagged

        # Calibrated severity relative to each component's threshold (>= 1.0 iff component flagged)
        dup_rel = 1.8 if dup_res.is_flagged else 0.0
        # An unreliable amount baseline (Others / below minimum history) must not inflate severity
        z_rel = (
            0.0
            if z_res.low_confidence
            else z_res.contributions.get("robust_z", 0.0)
            / max(self._thresholds.zscore_threshold, 1e-6)
        )
        if_rel = if_res.score / max(self._thresholds.isolation_forest_threshold, 1e-6)
        vel_peak = max(
            vel_res.contributions.get("txns_merchant_1h", 0.0),
            0.75 * vel_res.contributions.get("txns_wallet_1h", 0.0),
        )
        vel_rel = vel_peak / max(self._thresholds.velocity_threshold, 1e-6)

        max_rel = max(dup_rel, z_rel, if_rel, vel_rel)
        # Map calibrated severity monotonically into [0, 1] with 0.50 as union flag boundary
        calibrated_score = min(1.0, 0.5 * max_rel)

        merged_reasons: list[str] = []
        for res in (dup_res, vel_res, z_res, if_res):
            for r in res.reasons:
                if r not in merged_reasons:
                    merged_reasons.append(r)

        if flagged and not merged_reasons:
            merged_reasons.append("anomalous transaction detected")

        merged_contrib = {
            **if_res.contributions,
            **vel_res.contributions,
            **z_res.contributions,
            **dup_res.contributions,
        }

        if dup_res.is_flagged:
            reason_type = "duplicate_charge"
        elif vel_res.is_flagged:
            reason_type = "burst_small"
        elif if_res.is_flagged and if_res.anomaly_reason_type != "normal":
            reason_type = if_res.anomaly_reason_type
        elif z_res.is_flagged:
            reason_type = "amount_spike"
        else:
            reason_type = "normal"

        # Low confidence only when every component that raised the flag relied on a thin baseline
        # (a duplicate/velocity flag is not weakened by short amount history).
        flagging = [r for r in (dup_res, z_res, if_res, vel_res) if r.is_flagged]
        if flagging:
            low_confidence = all(r.low_confidence for r in flagging)
        else:
            low_confidence = z_res.low_confidence or if_res.low_confidence

        return AnomalyScore(
            score=round(calibrated_score, 6),
            is_flagged=flagged,
            severity=severity_from_score(calibrated_score),
            anomaly_reason_type=reason_type,
            reasons=tuple(merged_reasons),
            contributions=merged_contrib,
            low_confidence=low_confidence,
            config_version=self._thresholds.version,
        )
