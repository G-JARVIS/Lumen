from datetime import UTC, datetime, timedelta

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from ml.models.anomaly.combined import CombinedAnomalyDetector
from ml.models.anomaly.interface import AnomalyTxn, load_anomaly_thresholds
from ml.models.anomaly.isolation_forest import IsolationForestDetector, extract_features
from ml.models.anomaly.rules import DuplicateChargeDetector
from ml.models.anomaly.velocity import VelocityBurstDetector
from ml.models.anomaly.zscore import RobustZScoreDetector


def _make_normal_history(n: int = 30, scale: int = 1) -> list[AnomalyTxn]:
    base = datetime(2026, 1, 1, 13, 0, tzinfo=UTC)
    return [
        AnomalyTxn(
            txn_id=f"h-{i}",
            occurred_at=base + timedelta(days=i),
            amount_minor=(30_000 + (i % 5) * 2_000) * scale,
            merchant_norm="swiggy",
            category="Food & Dining",
            wallet_type="upi",
        )
        for i in range(n)
    ]


def test_cold_start_uses_global_prior_and_sets_low_confidence() -> None:
    det = RobustZScoreDetector()
    short_history = _make_normal_history(n=3)
    target = AnomalyTxn(
        txn_id="t-1",
        occurred_at=datetime(2026, 2, 1, 14, 0, tzinfo=UTC),
        amount_minor=500_000,
        merchant_norm="swiggy",
        category="Food & Dining",
    )
    res = det.score(target, short_history)
    assert res.low_confidence is True
    assert res.is_flagged is True
    assert any("Food & Dining" in r for r in res.reasons)


def test_union_combiner_recall_at_least_best_single_component() -> None:
    cfg = load_anomaly_thresholds()
    history = _make_normal_history(n=30)

    x_norm = np.vstack([extract_features(t, history[:i])[0] for i, t in enumerate(history) if i >= 5])
    if_det = IsolationForestDetector(thresholds=cfg).fit(x_norm)
    z_det = RobustZScoreDetector(thresholds=cfg)
    dup_det = DuplicateChargeDetector(thresholds=cfg)
    vel_det = VelocityBurstDetector(thresholds=cfg)
    comb = CombinedAnomalyDetector(
        zscore_detector=z_det,
        iforest_detector=if_det,
        duplicate_detector=dup_det,
        velocity_detector=vel_det,
        thresholds=cfg,
    )

    spike = AnomalyTxn(
        txn_id="spike",
        occurred_at=datetime(2026, 2, 5, 14, 0, tzinfo=UTC),
        amount_minor=450_000,
        merchant_norm="swiggy",
        category="Food & Dining",
    )
    dup = AnomalyTxn(
        txn_id="dup",
        occurred_at=history[-1].occurred_at + timedelta(minutes=15),
        amount_minor=history[-1].amount_minor,
        merchant_norm=history[-1].merchant_norm,
        category=history[-1].category,
    )
    burst_hist = history + [
        AnomalyTxn(
            txn_id=f"b-{i}",
            occurred_at=datetime(2026, 2, 6, 15, i * 3, tzinfo=UTC),
            amount_minor=20_000,
            merchant_norm="swiggy",
            category="Food & Dining",
        )
        for i in range(3)
    ]
    burst_target = AnomalyTxn(
        txn_id="b-3",
        occurred_at=datetime(2026, 2, 6, 15, 12, tzinfo=UTC),
        amount_minor=20_000,
        merchant_norm="swiggy",
        category="Food & Dining",
    )

    for target, hist in [(spike, history), (dup, history), (burst_target, burst_hist)]:
        comp_flags = [
            z_det.score(target, hist).is_flagged,
            if_det.score(target, hist).is_flagged,
            dup_det.score(target, hist).is_flagged,
            vel_det.score(target, hist).is_flagged,
        ]
        comb_res = comb.score(target, hist)
        assert comb_res.is_flagged == any(comp_flags)
        if comb_res.is_flagged:
            assert len(comb_res.reasons) >= 1


@given(scale=st.integers(min_value=1, max_value=100))
@settings(max_examples=25)
def test_property_scaling_all_amounts_by_constant_preserves_zscore_flag(scale: int) -> None:
    det = RobustZScoreDetector()
    h1 = _make_normal_history(n=25, scale=1)
    h2 = _make_normal_history(n=25, scale=scale)
    t1 = AnomalyTxn(
        txn_id="t",
        occurred_at=datetime(2026, 2, 1, 14, 0, tzinfo=UTC),
        amount_minor=250_000,
        merchant_norm="swiggy",
        category="Food & Dining",
    )
    t2 = AnomalyTxn(
        txn_id="t",
        occurred_at=datetime(2026, 2, 1, 14, 0, tzinfo=UTC),
        amount_minor=250_000 * scale,
        merchant_norm="swiggy",
        category="Food & Dining",
    )
    assert det.score(t1, h1).is_flagged == det.score(t2, h2).is_flagged


def test_property_adding_one_normal_txn_does_not_flag_history() -> None:
    det = RobustZScoreDetector()
    history = _make_normal_history(n=25)
    extra = AnomalyTxn(
        txn_id="extra",
        occurred_at=datetime(2026, 2, 1, 13, 0, tzinfo=UTC),
        amount_minor=32_000,
        merchant_norm="swiggy",
        category="Food & Dining",
    )
    extended = history + [extra]
    flags = [det.score(t, extended[:i]).is_flagged for i, t in enumerate(extended) if i >= 20]
    assert not any(flags)
