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
        ("quarterly", cfg.quarterly_days, cfg.quarterly_tolerance_days, cfg.min_occurrences_default),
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
            if not m_norm or m_norm == "unknown":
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
                (dates_sorted[i] - dates_sorted[i - 1]).days
                for i in range(1, len(dates_sorted))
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
                matched = 0
                for g in gaps:
                    if abs(g - period_days) <= tol_days or (
                        interval_name != "yearly" and abs(g - 2 * period_days) <= tol_days
                    ):
                        matched += 1
                regularity = matched / len(gaps)
                if regularity < 0.60:
                    continue

                recent_amounts = amounts_sorted[-min(3, len(amounts_sorted)) :]
                recent_cv = _cv(recent_amounts)
                overall_cv = _cv(amounts_sorted)
                effective_cv = min(recent_cv, overall_cv)
                if effective_cv > self._cfg.variable_cv_max:
                    continue

                # Yearly with only 2 occurrences requires tight amount stability
                if interval_name == "yearly" and len(dates_sorted) == 2 and effective_cv > self._cfg.fixed_cv_max:
                    continue

                is_variable = recent_cv > self._cfg.fixed_cv_max
                amount_score = max(0.0, 1.0 - (effective_cv / max(self._cfg.variable_cv_max, 1e-6)))
                confidence = round(0.60 * regularity + 0.40 * amount_score, 4)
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
