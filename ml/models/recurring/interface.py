"""Data structures and YAML config loader for recurring payment detection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

import yaml

_DEFAULT_THRESHOLDS_PATH = Path(__file__).resolve().parents[2] / "config/recurring_thresholds.yaml"


@dataclass(frozen=True, slots=True)
class RecurringTxn:
    """Normalized expense transaction for recurring detection."""

    occurred_at: datetime
    amount_minor: int
    merchant_norm: str
    txn_type: str = "expense"


@dataclass(frozen=True, slots=True)
class RecurringCandidate:
    """Detected recurring payment or subscription candidate."""

    merchant_norm: str
    interval: str  # "weekly" | "monthly" | "quarterly" | "yearly"
    confidence: float
    expected_next_date: date
    typical_amount_minor: int
    annualised_cost_minor: int
    is_variable: bool
    occurrence_count: int
    reason: str
    config_version: str


@dataclass(frozen=True, slots=True)
class RecurringThresholds:
    """Versioned thresholds loaded from recurring_thresholds.yaml."""

    version: str
    min_occurrences_default: int
    min_occurrences_yearly: int
    weekly_days: int
    weekly_tolerance_days: int
    monthly_days: int
    monthly_tolerance_days: int
    quarterly_days: int
    quarterly_tolerance_days: int
    yearly_days: int
    yearly_tolerance_days: int
    fixed_cv_max: float
    variable_cv_max: float
    min_median_gap_days: float
    min_confidence: float
    recurring_amount_deviation_pct: float


@lru_cache(maxsize=4)
def load_recurring_thresholds(path: Path | None = None) -> RecurringThresholds:
    """Load recurring detection thresholds from YAML config."""
    target = path or _DEFAULT_THRESHOLDS_PATH
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    return RecurringThresholds(
        version=str(raw["version"]),
        min_occurrences_default=int(raw["min_occurrences_default"]),
        min_occurrences_yearly=int(raw["min_occurrences_yearly"]),
        weekly_days=int(raw["weekly_days"]),
        weekly_tolerance_days=int(raw["weekly_tolerance_days"]),
        monthly_days=int(raw["monthly_days"]),
        monthly_tolerance_days=int(raw["monthly_tolerance_days"]),
        quarterly_days=int(raw["quarterly_days"]),
        quarterly_tolerance_days=int(raw["quarterly_tolerance_days"]),
        yearly_days=int(raw["yearly_days"]),
        yearly_tolerance_days=int(raw["yearly_tolerance_days"]),
        fixed_cv_max=float(raw["fixed_cv_max"]),
        variable_cv_max=float(raw["variable_cv_max"]),
        min_median_gap_days=float(raw["min_median_gap_days"]),
        min_confidence=float(raw["min_confidence"]),
        recurring_amount_deviation_pct=float(raw["recurring_amount_deviation_pct"]),
    )
