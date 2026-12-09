"""Phase 8c: duplicate-charge minimum amount (configurable) and softened alert wording."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from ml.models.anomaly.interface import AnomalyTxn, load_anomaly_thresholds
from ml.models.anomaly.rules import DuplicateChargeDetector
from ml.models.anomaly.velocity import VelocityBurstDetector

_T0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


def _pair(amount_minor: int, merchant: str = "zepto") -> tuple[AnomalyTxn, list[AnomalyTxn]]:
    first = AnomalyTxn(
        txn_id="first",
        occurred_at=_T0,
        amount_minor=amount_minor,
        merchant_norm=merchant,
        category="Groceries",
    )
    second = AnomalyTxn(
        txn_id="second",
        occurred_at=_T0 + timedelta(minutes=12),
        amount_minor=amount_minor,
        merchant_norm=merchant,
        category="Groceries",
    )
    return second, [first]


def test_committed_config_sets_duplicate_minimum_to_rs_500() -> None:
    assert load_anomaly_thresholds().duplicate_min_amount_minor == 50_000


def test_duplicate_minimum_defaults_to_rs_500_when_key_missing(tmp_path: Path) -> None:
    committed = Path(__file__).resolve().parents[1] / "config" / "anomaly_thresholds.yaml"
    raw = yaml.safe_load(committed.read_text(encoding="utf-8"))
    raw.pop("duplicate_min_amount_minor")
    legacy = tmp_path / "legacy_thresholds.yaml"
    legacy.write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert load_anomaly_thresholds(legacy).duplicate_min_amount_minor == 50_000


@pytest.mark.parametrize(
    ("amount_minor", "flagged"),
    [(5_100, False), (28_300, False), (49_999, False), (50_000, True), (213_500, True)],
)
def test_duplicate_rule_ignores_amounts_below_minimum(amount_minor: int, flagged: bool) -> None:
    target, history = _pair(amount_minor)
    res = DuplicateChargeDetector(thresholds=load_anomaly_thresholds()).score(target, history)
    assert res.is_flagged is flagged
    assert res.anomaly_reason_type == ("duplicate_charge" if flagged else "normal")


def test_duplicate_minimum_is_configurable() -> None:
    cfg = replace(load_anomaly_thresholds(), duplicate_min_amount_minor=10_000)
    target, history = _pair(28_300)
    assert DuplicateChargeDetector(thresholds=cfg).score(target, history).is_flagged
    cfg_off = replace(cfg, duplicate_min_amount_minor=0)
    small, small_hist = _pair(5_100)
    assert DuplicateChargeDetector(thresholds=cfg_off).score(small, small_hist).is_flagged


def test_duplicate_reason_says_possible_duplicate() -> None:
    target, history = _pair(213_500, merchant="amazon")
    res = DuplicateChargeDetector(thresholds=load_anomaly_thresholds()).score(target, history)
    assert res.reasons == ("Possible duplicate: ₹2,135 at amazon charged twice within 12 min",)


def test_burst_reason_says_unusually_many_transactions() -> None:
    history = [
        AnomalyTxn(
            txn_id=f"b-{i}",
            occurred_at=_T0 + timedelta(minutes=4 * i),
            amount_minor=30_000,
            merchant_norm="blinkit",
            category="Groceries",
        )
        for i in range(3)
    ]
    target = AnomalyTxn(
        txn_id="b-3",
        occurred_at=_T0 + timedelta(minutes=12),
        amount_minor=38_900,
        merchant_norm="blinkit",
        category="Groceries",
    )
    res = VelocityBurstDetector(thresholds=load_anomaly_thresholds()).score(target, history)
    assert res.is_flagged
    assert res.reasons == ("Unusually many transactions: 4 in 60 minutes (blinkit)",)
