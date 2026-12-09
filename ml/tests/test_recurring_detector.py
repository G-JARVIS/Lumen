from datetime import UTC, date, datetime, timedelta

from ml.models.recurring.detector import RecurringDetector, should_suppress_amount_anomaly
from ml.models.recurring.interface import RecurringTxn


def test_merchant_aliases_detected_as_single_subscription() -> None:
    txns = [
        RecurringTxn(datetime(2026, 1, 5, 10, 0, tzinfo=UTC), 64_900, "NETFLIX.COM"),
        RecurringTxn(datetime(2026, 2, 5, 10, 0, tzinfo=UTC), 64_900, "NETFLIX INDIA"),
        RecurringTxn(datetime(2026, 3, 5, 10, 0, tzinfo=UTC), 64_900, "NFLX"),
        RecurringTxn(datetime(2026, 4, 5, 10, 0, tzinfo=UTC), 64_900, "NETFLIX.COM"),
    ]
    cands = RecurringDetector().detect(txns)
    assert len(cands) == 1
    assert cands[0].merchant_norm == "netflix"
    assert cands[0].interval == "monthly"
    assert cands[0].occurrence_count == 4


def test_yearly_subscription_with_two_occurrences_detected() -> None:
    txns = [
        RecurringTxn(datetime(2025, 3, 12, 9, 0, tzinfo=UTC), 149_900, "AMAZON PRIME"),
        RecurringTxn(datetime(2026, 3, 13, 9, 0, tzinfo=UTC), 149_900, "AMAZON PRIME"),
    ]
    cands = RecurringDetector().detect(txns)
    assert len(cands) == 1
    assert cands[0].interval == "yearly"
    assert cands[0].annualised_cost_minor == 149_900


def test_variable_monthly_bill_missed_month_and_daily_coffee_excluded() -> None:
    txns = [
        # Variable monthly electricity bill with 1 missed month
        RecurringTxn(datetime(2026, 1, 10, 11, 0, tzinfo=UTC), 120_000, "BESCOM"),
        RecurringTxn(datetime(2026, 2, 10, 11, 0, tzinfo=UTC), 145_000, "BESCOM"),
        RecurringTxn(datetime(2026, 4, 10, 11, 0, tzinfo=UTC), 160_000, "BESCOM"),
        RecurringTxn(datetime(2026, 5, 10, 11, 0, tzinfo=UTC), 135_000, "BESCOM"),
    ] + [
        # Daily coffee shop (non-recurring)
        RecurringTxn(
            datetime(2026, 5, 1, 9, 0, tzinfo=UTC) + timedelta(days=i), 25_000, "CHAI POINT"
        )
        for i in range(15)
    ]
    cands = RecurringDetector().detect(txns)
    merchants = {c.merchant_norm for c in cands}
    assert "bescom" in merchants
    assert "chai point" not in merchants
    bescom = next(c for c in cands if c.merchant_norm == "bescom")
    assert bescom.is_variable is True


def test_recurring_suppression_and_price_hike_flagging() -> None:
    cands = RecurringDetector().detect(
        [
            RecurringTxn(datetime(2026, m, 5, 10, 0, tzinfo=UTC), 1_800_000, "rent")
            for m in range(1, 5)
        ]
    )
    suppressed, _ = should_suppress_amount_anomaly(
        merchant_norm="rent",
        amount_minor=1_800_000,
        occurred_date=date(2026, 5, 5),
        recurring_candidates=cands,
    )
    assert suppressed is True

    suppressed_hike, reason = should_suppress_amount_anomaly(
        merchant_norm="rent",
        amount_minor=2_500_000,
        occurred_date=date(2026, 5, 5),
        recurring_candidates=cands,
    )
    assert suppressed_hike is False
    assert reason is not None and "changed" in reason


# --- Phase 8b: generic-merchant rejection and graded confidence ---------------------------

import pytest  # noqa: E402
from ml.models.recurring.detector import (  # noqa: E402
    is_generic_merchant,
    recurring_confidence,
)


def _monthly(
    merchant: str,
    n: int,
    *,
    amounts: list[int] | None = None,
    jitter_days: list[int] | None = None,
) -> list[RecurringTxn]:
    start = datetime(2025, 1, 5, 10, 0, tzinfo=UTC)
    return [
        RecurringTxn(
            start + timedelta(days=30 * i + (jitter_days[i] if jitter_days else 0)),
            amounts[i] if amounts else 49_900,
            merchant,
        )
        for i in range(n)
    ]


@pytest.mark.parametrize(
    "raw",
    [
        "BILL",
        "PAYMENT",
        "UPI/TRANSFER",
        "UPI",
        "BILL PAYMENT",
        "NEFT TRANSFER TO 4821",
        "AUTOPAY MANDATE",
    ],
)
def test_generic_narrations_are_never_recurring_merchants(raw: str) -> None:
    assert RecurringDetector().detect(_monthly(raw, 8)) == []


def test_is_generic_merchant_token_rules() -> None:
    assert is_generic_merchant("")
    assert is_generic_merchant("bill payment")
    assert is_generic_merchant("transfer to 4821")
    assert not is_generic_merchant("bescom bill payment")
    assert not is_generic_merchant("netflix")
    assert not is_generic_merchant("rent")


def test_specific_merchant_with_generic_words_is_still_detected() -> None:
    cands = RecurringDetector().detect(_monthly("BESCOM BILL PAYMENT", 6))
    assert [c.merchant_norm for c in cands] == ["bescom bill payment"]


def test_confidence_grows_with_occurrences_and_never_saturates() -> None:
    det = RecurringDetector()
    confs = [det.detect(_monthly("SPOTIFY", n))[0].confidence for n in (3, 6, 12, 24)]
    assert confs == sorted(confs)
    assert len(set(confs)) == len(confs)  # strictly increasing
    assert all(c < 1.0 for c in confs)
    assert confs[-1] - confs[0] >= 0.05  # occurrence count materially changes confidence


def test_confidence_drops_with_interval_variance() -> None:
    det = RecurringDetector()
    steady = det.detect(_monthly("SPOTIFY", 6))[0].confidence
    jittery = det.detect(_monthly("SPOTIFY", 6, jitter_days=[0, 2, -1, 2, -2, 1]))[0].confidence
    assert jittery < steady - 0.05


def test_confidence_drops_with_amount_instability() -> None:
    det = RecurringDetector()
    fixed = det.detect(_monthly("BESCOM", 6))[0]
    variable = det.detect(
        _monthly("BESCOM", 6, amounts=[100_000, 125_000, 90_000, 130_000, 105_000, 120_000])
    )[0]
    assert variable.is_variable is True
    assert variable.confidence < fixed.confidence - 0.05


def test_recurring_confidence_components_are_bounded_and_monotone() -> None:
    kwargs = {"tolerance_days": 5, "variable_cv_max": 0.35}
    perfect = recurring_confidence(
        regularity=1.0,
        interval_residuals_days=[0.0] * 100,
        amount_cv=0.0,
        occurrence_count=101,
        **kwargs,
    )
    assert 0.99 < perfect < 1.0
    worst = recurring_confidence(
        regularity=0.0, interval_residuals_days=[], amount_cv=1.0, occurrence_count=1, **kwargs
    )
    assert worst == 0.0
    base = {
        "regularity": 1.0,
        "interval_residuals_days": [0.0, 0.0],
        "amount_cv": 0.0,
        "occurrence_count": 3,
    }
    ref = recurring_confidence(**base, **kwargs)  # type: ignore[arg-type]
    assert recurring_confidence(**{**base, "regularity": 0.7}, **kwargs) < ref  # type: ignore[arg-type]
    assert recurring_confidence(**{**base, "interval_residuals_days": [3.0, -3.0]}, **kwargs) < ref  # type: ignore[arg-type]
    assert recurring_confidence(**{**base, "amount_cv": 0.2}, **kwargs) < ref  # type: ignore[arg-type]
    assert recurring_confidence(**{**base, "occurrence_count": 6}, **kwargs) > ref  # type: ignore[arg-type]
