"""Algorithmic recurring payment detector (no deep learning)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta

import numpy as np

from ml.features.text import extract_merchant
from ml.models.recurring.interface import (
    RecurringCandidate,
    RecurringThresholds,
    RecurringTxn,
    load_recurring_thresholds,
)

# Payment-rail, direction and filler tokens that never identify a merchant on their own.
# A narration whose every token is in this set (or numeric) is not a recurring merchant.
GENERIC_NON_MERCHANT_TOKENS: frozenset[str] = frozenset(
    {
        "bill", "bills", "payment", "payments", "pay", "paid", "transfer", "transfers",
        "sent", "received", "upi", "pos", "imps", "neft", "rtgs", "ach", "ecs", "nach",
        "autopay", "mandate", "cash", "atm", "withdrawal", "deposit", "transaction",
        "transactions", "charge", "charges", "debit", "credit", "fee", "fees", "recharge",
        "subscription", "misc", "miscellaneous", "unknown", "other", "others", "online",
        "account", "ac", "to", "from", "for", "by", "via", "and", "the", "of",
    }
)  # fmt: skip

# Confidence weights (sum to 1.0). Occurrence evidence uses gaps / (gaps + K), so
# confidence approaches but never reaches 1.0.
_W_REGULARITY = 0.30
_W_INTERVAL = 0.20
_W_AMOUNT = 0.25
_W_OCCURRENCE = 0.25
_OCCURRENCE_HALF_SATURATION_GAPS = 2.0


def is_generic_merchant(merchant_norm: str) -> bool:
    """True if a normalised merchant string contains no merchant-identifying token."""
    tokens = merchant_norm.split()
    if not tokens:
        return True
    return all(tok in GENERIC_NON_MERCHANT_TOKENS or tok.isdigit() for tok in tokens)


def recurring_confidence(
    *,
    regularity: float,
    interval_residuals_days: Sequence[float],
    tolerance_days: int,
    amount_cv: float,
    variable_cv_max: float,
    occurrence_count: int,
) -> float:
    """Graded confidence in [0, 1) from occurrences, interval variance and amount stability.

    - regularity: share of gaps matching the period (or 2x period for a missed cycle)
    - interval stability: 1 - std(gap - k*period) / tolerance (single gap: |residual| / tol)
    - amount stability: 1 - CV / variable_cv_max
    - occurrence evidence: gaps / (gaps + K)
    """
    tol = max(float(tolerance_days), 1.0)
    if len(interval_residuals_days) >= 2:
        spread = float(np.std(interval_residuals_days))
    elif interval_residuals_days:
        spread = abs(float(interval_residuals_days[0]))
    else:
        spread = tol
    interval_score = max(0.0, 1.0 - spread / tol)
    amount_score = max(0.0, 1.0 - amount_cv / max(variable_cv_max, 1e-6))
    gaps = max(occurrence_count - 1, 0)
    occurrence_score = gaps / (gaps + _OCCURRENCE_HALF_SATURATION_GAPS)
    conf = (
        _W_REGULARITY * regularity
        + _W_INTERVAL * interval_score
        + _W_AMOUNT * amount_score
        + _W_OCCURRENCE * occurrence_score
    )
    return round(min(conf, 0.9999), 4)


def _cv(values: Sequence[int]) -> float:
    if len(values) < 2:
        return 0.0
    arr = np.asarray(values, dtype=float)
    mean = float(np.mean(arr))
    if mean <= 0:
        return 1.0
    return float(np.std(arr) / mean)


def _interval_specs(cfg: RecurringThresholds) -> tuple[tuple[str, int, int, int], ...]:
    return (
        ("weekly", cfg.weekly_days, cfg.weekly_tolerance_days, cfg.min_occurrences_default),
        ("monthly", cfg.monthly_days, cfg.monthly_tolerance_days, cfg.min_occurrences_default),
        (
            "quarterly",
            cfg.quarterly_days,
            cfg.quarterly_tolerance_days,
            cfg.min_occurrences_default,
        ),
        ("yearly", cfg.yearly_days, cfg.yearly_tolerance_days, cfg.min_occurrences_yearly),
    )


def _tolerance_for_interval(interval: str, cfg: RecurringThresholds) -> tuple[int, int]:
    for name, days, tol, _ in _interval_specs(cfg):
        if name == interval:
            return days, tol
    return cfg.monthly_days, cfg.monthly_tolerance_days


def should_suppress_amount_anomaly(
    *,
    merchant_norm: str,
    amount_minor: int,
    occurred_date: date,
    recurring_candidates: Sequence[RecurringCandidate],
    confirmed_merchants: set[str] | None = None,
    thresholds: RecurringThresholds | None = None,
) -> tuple[bool, str | None]:
    """Suppress amount-based anomaly alerts for confirmed/high-confidence recurring bills
    unless amount deviates materially (> recurring_amount_deviation_pct) or date is off-cycle.
    """
    cfg = thresholds or load_recurring_thresholds()
    confirmed = confirmed_merchants or set()
    for cand in recurring_candidates:
        if cand.merchant_norm != merchant_norm:
            continue
        if cand.merchant_norm not in confirmed and cand.confidence < 0.80:
            continue

        typical = max(cand.typical_amount_minor, 1)
        amt_dev = abs(amount_minor - typical) / typical
        period_days, tol_days = _tolerance_for_interval(cand.interval, cfg)
        date_diff = abs((occurred_date - cand.expected_next_date).days)
        # Allow on-cycle hits (within tolerance modulo period)
        phase_diff = min(date_diff % period_days, period_days - (date_diff % period_days))

        if amt_dev <= cfg.recurring_amount_deviation_pct and phase_diff <= tol_days:
            return True, None

        reasons: list[str] = []
        if amt_dev > cfg.recurring_amount_deviation_pct:
            reasons.append(
                f"Recurring {cand.merchant_norm} amount changed "
                f"(₹{amount_minor/100:,.0f} vs usual ₹{typical/100:,.0f})"
            )
        if phase_diff > tol_days:
            reasons.append(
                f"Recurring {cand.merchant_norm} billed off-cycle ({phase_diff}d from expected)"
            )
        return False, "; ".join(reasons)

    return False, None


class RecurringDetector:
    """Rule + statistical regularity detector for subscriptions and recurring bills."""

    def __init__(self, thresholds: RecurringThresholds | None = None) -> None:
        self._cfg = thresholds or load_recurring_thresholds()

    def detect(self, transactions: Sequence[RecurringTxn]) -> list[RecurringCandidate]:
        by_merchant: dict[str, list[RecurringTxn]] = defaultdict(list)
        for txn in transactions:
            if txn.txn_type != "expense" or txn.amount_minor <= 0:
                continue
            m_norm = extract_merchant(txn.merchant_norm)
            if not m_norm or is_generic_merchant(m_norm):
                continue
            by_merchant[m_norm].append(txn)

        results: list[RecurringCandidate] = []
        for merchant, txns in by_merchant.items():
            txns_sorted = sorted(txns, key=lambda t: t.occurred_at)
            # Collapse same-day multiple hits into daily sums for gap calculation
            daily_amounts: dict[date, int] = defaultdict(int)
            for t in txns_sorted:
                daily_amounts[t.occurred_at.date()] += t.amount_minor
            dates_sorted = sorted(daily_amounts.keys())
            amounts_sorted = [daily_amounts[d] for d in dates_sorted]

            if len(dates_sorted) < 2:
                continue

            gaps = [
                (dates_sorted[i] - dates_sorted[i - 1]).days for i in range(1, len(dates_sorted))
            ]
            median_gap = float(np.median(gaps))
            # Filter out frequent non-recurring merchants (e.g., daily coffee shops)
            if median_gap < self._cfg.min_median_gap_days:
                continue

            best_candidate: RecurringCandidate | None = None
            for interval_name, period_days, tol_days, min_occ in _interval_specs(self._cfg):
                if len(dates_sorted) < min_occ:
                    continue

                # Count gaps matching 1x period (+-tol) or 2x period (+-tol, missed month)
                residuals: list[float] = []
                for g in gaps:
                    if abs(g - period_days) <= tol_days:
                        residuals.append(float(g - period_days))
                    elif interval_name != "yearly" and abs(g - 2 * period_days) <= tol_days:
                        residuals.append(float(g - 2 * period_days))
                regularity = len(residuals) / len(gaps)
                if regularity < 0.60:
                    continue

                recent_amounts = amounts_sorted[-min(3, len(amounts_sorted)) :]
                recent_cv = _cv(recent_amounts)
                overall_cv = _cv(amounts_sorted)
                effective_cv = min(recent_cv, overall_cv)
                if effective_cv > self._cfg.variable_cv_max:
                    continue

                # Yearly with only 2 occurrences requires tight amount stability
                if (
                    interval_name == "yearly"
                    and len(dates_sorted) == 2
                    and effective_cv > self._cfg.fixed_cv_max
                ):
                    continue

                is_variable = recent_cv > self._cfg.fixed_cv_max
                confidence = recurring_confidence(
                    regularity=regularity,
                    interval_residuals_days=residuals,
                    tolerance_days=tol_days,
                    amount_cv=effective_cv,
                    variable_cv_max=self._cfg.variable_cv_max,
                    occurrence_count=len(dates_sorted),
                )
                if confidence < self._cfg.min_confidence:
                    continue

                typical_amount = int(round(float(np.median(recent_amounts))))
                annualised = int(round(typical_amount * (365.0 / period_days)))
                expected_next = dates_sorted[-1] + timedelta(days=period_days)
                bill_kind = "variable" if is_variable else "fixed"
                rupees = typical_amount / 100.0
                reason = (
                    f"Detected {interval_name} {bill_kind} bill "
                    f"({len(dates_sorted)} occurrences, ~₹{rupees:,.0f})"
                )
                cand = RecurringCandidate(
                    merchant_norm=merchant,
                    interval=interval_name,
                    confidence=confidence,
                    expected_next_date=expected_next,
                    typical_amount_minor=typical_amount,
                    annualised_cost_minor=annualised,
                    is_variable=is_variable,
                    occurrence_count=len(dates_sorted),
                    reason=reason,
                    config_version=self._cfg.version,
                )
                if best_candidate is None or cand.confidence > best_candidate.confidence:
                    best_candidate = cand

            if best_candidate is not None:
                results.append(best_candidate)

        results.sort(key=lambda c: c.confidence, reverse=True)
        return results
