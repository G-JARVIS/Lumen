"""Common interface and threshold loader for transaction anomaly detectors."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Protocol, runtime_checkable

import yaml

_DEFAULT_THRESHOLDS_PATH = Path(__file__).resolve().parents[2] / "config/anomaly_thresholds.yaml"

# Global category priors in paise (median_minor, mad_minor) used during cold start (< 20 txns)
GLOBAL_CATEGORY_PRIORS_MINOR: dict[str, tuple[float, float]] = {
    "Food & Dining": (35_000.0, 15_000.0),
    "Groceries": (45_000.0, 22_000.0),
    "Transport": (18_000.0, 9_000.0),
    "Shopping": (150_000.0, 75_000.0),
    "Bills & Utilities": (120_000.0, 50_000.0),
    "Entertainment": (40_000.0, 20_000.0),
    "Health": (65_000.0, 30_000.0),
    "Education": (150_000.0, 75_000.0),
    "Travel": (350_000.0, 150_000.0),
    "Investments": (500_000.0, 200_000.0),
    "Rent": (1_800_000.0, 400_000.0),
    "Housing & Rent": (1_800_000.0, 400_000.0),
    "Others": (50_000.0, 25_000.0),
}


@dataclass(frozen=True, slots=True)
class AnomalyTxn:
    """Normalized transaction record for anomaly detection."""

    txn_id: str
    occurred_at: datetime
    amount_minor: int
    merchant_norm: str
    category: str
    wallet_type: str = "upi"
    txn_type: str = "expense"


@dataclass(frozen=True, slots=True)
class AnomalyScore:
    """Anomaly detection output with human-readable reasons and feature contributions."""

    score: float
    is_flagged: bool
    severity: str  # "low" | "medium" | "high"
    anomaly_reason_type: str
    reasons: tuple[str, ...]
    contributions: dict[str, float]
    low_confidence: bool
    config_version: str


@dataclass(frozen=True, slots=True)
class AnomalyThresholds:
    """Versioned thresholds and caps loaded from anomaly_thresholds.yaml."""

    version: str
    tuned_on: str
    cold_start_min_category_txns: int
    min_merchant_txns: int
    alert_budget_pct: float
    daily_alert_cap_per_user: int
    target_fp_per_user_month: float
    duplicate_window_minutes: int
    zscore_threshold: float
    isolation_forest_threshold: float
    velocity_threshold: float
    combined_threshold: float
    duplicate_min_amount_minor: int = 50_000


@lru_cache(maxsize=4)
def load_anomaly_thresholds(path: Path | None = None) -> AnomalyThresholds:
    """Load anomaly thresholds and caps from YAML config."""
    target = path or _DEFAULT_THRESHOLDS_PATH
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    return AnomalyThresholds(
        version=str(raw["version"]),
        tuned_on=str(raw["tuned_on"]),
        cold_start_min_category_txns=int(raw["cold_start_min_category_txns"]),
        min_merchant_txns=int(raw.get("min_merchant_txns", 5)),
        alert_budget_pct=float(raw["alert_budget_pct"]),
        daily_alert_cap_per_user=int(raw["daily_alert_cap_per_user"]),
        target_fp_per_user_month=float(raw["target_fp_per_user_month"]),
        duplicate_window_minutes=int(raw["duplicate_window_minutes"]),
        zscore_threshold=float(raw["zscore_threshold"]),
        isolation_forest_threshold=float(raw["isolation_forest_threshold"]),
        velocity_threshold=float(raw.get("velocity_threshold", 3.0)),
        combined_threshold=float(raw["combined_threshold"]),
        duplicate_min_amount_minor=int(raw.get("duplicate_min_amount_minor", 50_000)),
    )


def severity_from_score(score: float) -> str:
    if score >= 0.85:
        return "high"
    if score >= 0.60:
        return "medium"
    return "low"


@runtime_checkable
class AnomalyDetector(Protocol):
    """Common interface for transaction anomaly detectors."""

    model_name: str

    def score(
        self,
        target: AnomalyTxn,
        history: Sequence[AnomalyTxn],
    ) -> AnomalyScore:
        """Score a target transaction against the user's prior normal history."""
        ...
