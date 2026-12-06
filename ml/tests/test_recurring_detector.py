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
        RecurringTxn(datetime(2026, 5, 1, 9, 0, tzinfo=UTC) + timedelta(days=i), 25_000, "CHAI POINT")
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
