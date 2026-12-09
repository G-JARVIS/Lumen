from datetime import UTC, datetime, timedelta

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from ml.models.anomaly.combined import CombinedAnomalyDetector
from ml.models.anomaly.interface import (
    AnomalyScore,
    AnomalyThresholds,
    AnomalyTxn,
    load_anomaly_thresholds,
)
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


def _spike(amount_minor: int = 500_000, category: str = "Food & Dining") -> AnomalyTxn:
    return AnomalyTxn(
        txn_id="t-1",
        occurred_at=datetime(2026, 2, 1, 14, 0, tzinfo=UTC),
        amount_minor=amount_minor,
        merchant_norm="swiggy",
        category=category,
    )


def _with_category(history: list[AnomalyTxn], category: str) -> list[AnomalyTxn]:
    return [
        AnomalyTxn(
            txn_id=t.txn_id,
            occurred_at=t.occurred_at,
            amount_minor=t.amount_minor,
            merchant_norm=t.merchant_norm,
            category=category,
            wallet_type=t.wallet_type,
        )
        for t in history
    ]


def test_cold_start_below_min_history_skips_spike_alert_and_sets_low_confidence() -> None:
    det = RobustZScoreDetector()
    res = det.score(_spike(), _make_normal_history(n=3))  # ~15x the usual amount
    assert res.is_flagged is False
    assert res.low_confidence is True
    assert res.anomaly_reason_type == "normal"
    assert res.reasons == ()
    assert res.score == 0.0


def test_spike_flagging_respects_configured_min_merchant_history_boundary() -> None:
    cfg = load_anomaly_thresholds()
    det = RobustZScoreDetector(thresholds=cfg)
    n = cfg.min_merchant_txns
    assert n < cfg.cold_start_min_category_txns  # category baseline stays below minimum

    below = det.score(_spike(), _make_normal_history(n=n - 1))
    assert below.is_flagged is False and below.low_confidence is True

    at_min = det.score(_spike(), _make_normal_history(n=n))
    assert at_min.is_flagged is True and at_min.low_confidence is False
    assert at_min.anomaly_reason_type == "amount_spike"
    assert any("swiggy" in r for r in at_min.reasons)


def test_reliable_category_baseline_still_flags_amount_spike() -> None:
    det = RobustZScoreDetector()
    res = det.score(_spike(), _make_normal_history(n=30))
    assert res.is_flagged is True
    assert res.low_confidence is False
    assert res.reasons and "your usual" in res.reasons[0]
    assert "low history" not in res.reasons[0]


def test_others_category_never_raises_amount_spike_even_with_long_history() -> None:
    det = RobustZScoreDetector()
    history = _with_category(_make_normal_history(n=60), "Others")
    res = det.score(_spike(amount_minor=5_000_000, category="Others"), history)
    assert res.is_flagged is False
    assert res.low_confidence is True
    assert res.reasons == ()
    assert res.contributions["robust_z"] == 0.0


def _frugal_union(cfg: AnomalyThresholds) -> CombinedAnomalyDetector:
    class _NoIF:
        model_name = "disabled_if"

        def score(self, target: AnomalyTxn, history: list[AnomalyTxn]) -> AnomalyScore:
            return AnomalyScore(0.0, False, "low", "normal", (), {}, False, cfg.version)

    return CombinedAnomalyDetector(
        zscore_detector=RobustZScoreDetector(thresholds=cfg),
        iforest_detector=_NoIF(),  # type: ignore[arg-type]
        thresholds=cfg,
    )


def test_combined_low_history_spike_is_not_alerted_and_does_not_inflate_severity() -> None:
    cfg = load_anomaly_thresholds()
    res = _frugal_union(cfg).score(_spike(), _make_normal_history(n=3))
    assert res.is_flagged is False
    assert res.score < 0.5  # z (~58 here) must not push the union over its flag boundary
    assert res.low_confidence is True
    assert not any("your usual" in r for r in res.reasons)


def test_combined_duplicate_on_thin_history_is_not_marked_low_confidence() -> None:
    cfg = load_anomaly_thresholds()
    history = _make_normal_history(n=3, scale=2)  # Rs 600-680: above the duplicate minimum
    dup = AnomalyTxn(
        txn_id="dup",
        occurred_at=history[-1].occurred_at + timedelta(minutes=10),
        amount_minor=history[-1].amount_minor,
        merchant_norm=history[-1].merchant_norm,
        category=history[-1].category,
    )
    res = _frugal_union(cfg).score(dup, history)
    assert res.is_flagged is True
    assert res.anomaly_reason_type == "duplicate_charge"
    assert res.low_confidence is False


def test_isolation_forest_does_not_cite_amount_ratio_for_others_or_thin_baseline() -> None:
    cfg = load_anomaly_thresholds()
    history = _make_normal_history(n=30)
    x_norm = np.vstack(
        [extract_features(t, history[:i])[0] for i, t in enumerate(history) if i >= 5]
    )
    if_det = IsolationForestDetector(thresholds=cfg).fit(x_norm)

    others_hist = _with_category(history, "Others")
    for target, hist in [
        (_spike(amount_minor=5_000_000, category="Others"), others_hist),
        (_spike(amount_minor=5_000_000), history[:3]),
    ]:
        res = if_det.score(target, hist)
        assert not any("your usual" in r for r in res.reasons)
        assert res.anomaly_reason_type != "amount_spike"


def test_union_combiner_recall_at_least_best_single_component() -> None:
    cfg = load_anomaly_thresholds()
    history = _make_normal_history(n=30)

    x_norm = np.vstack(
        [extract_features(t, history[:i])[0] for i, t in enumerate(history) if i >= 5]
    )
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
    first_charge = AnomalyTxn(
        txn_id="dup-0",
        occurred_at=history[-1].occurred_at + timedelta(hours=1),
        amount_minor=60_000,
        merchant_norm="swiggy",
        category="Food & Dining",
    )
    dup_hist = history + [first_charge]
    dup = AnomalyTxn(
        txn_id="dup",
        occurred_at=first_charge.occurred_at + timedelta(minutes=15),
        amount_minor=60_000,
        merchant_norm="swiggy",
        category="Food & Dining",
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

    for target, hist in [(spike, history), (dup, dup_hist), (burst_target, burst_hist)]:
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
