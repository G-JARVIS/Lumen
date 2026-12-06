"""Calendar, lag, and rolling feature engineering for spending forecasters."""

from __future__ import annotations

import calendar
from datetime import date

import numpy as np

# Fixed Indian festival calendar dates (month, day) + surrounding shopping windows
_FESTIVAL_DATES: tuple[tuple[int, int], ...] = (
    (1, 1),    # New Year
    (1, 14),   # Makar Sankranti / Pongal
    (1, 26),   # Republic Day sales
    (3, 14),   # Holi window
    (8, 15),   # Independence Day sales
    (10, 20),  # Dussehra / Diwali season
    (11, 1),   # Diwali peak window
    (12, 25),  # Christmas / Year-end
)

FEATURE_NAMES: tuple[str, ...] = (
    "day_of_week",
    "is_weekend",
    "day_of_month",
    "is_month_end",
    "salary_day_proximity",
    "is_salary_window",
    "festival_flag",
    "lag_1",
    "lag_7",
    "lag_14",
    "lag_28",
    "rolling_mean_7",
    "rolling_std_7",
    "rolling_mean_28",
    "rolling_std_28",
)


def is_festival_window(d: date) -> int:
    """Return 1 if date falls within +-2 days of a major Indian festival/sale date."""
    for month, day in _FESTIVAL_DATES:
        try:
            fest = date(d.year, month, day)
        except ValueError:
            continue
        if abs((d - fest).days) <= 2:
            return 1
    return 0


def calendar_features(d: date) -> list[float]:
    """Compute calendar features for a single date."""
    days_in_month = calendar.monthrange(d.year, d.month)[1]
    dow = d.weekday()
    is_weekend = 1.0 if dow >= 5 else 0.0
    is_month_end = 1.0 if d.day >= days_in_month - 2 else 0.0
    salary_prox = float(min(d.day - 1, days_in_month - d.day))
    is_salary_win = 1.0 if (d.day <= 5 or d.day >= days_in_month - 1) else 0.0
    fest = float(is_festival_window(d))
    return [
        float(dow),
        is_weekend,
        float(d.day),
        is_month_end,
        salary_prox,
        is_salary_win,
        fest,
    ]


def lag_rolling_features(history: list[float]) -> list[float]:
    """Compute lag and rolling window features from historical daily values up to t-1."""
    n = len(history)
    fallback = float(np.mean(history)) if n > 0 else 0.0
    lag_1 = history[-1] if n >= 1 else fallback
    lag_7 = history[-7] if n >= 7 else fallback
    lag_14 = history[-14] if n >= 14 else fallback
    lag_28 = history[-28] if n >= 28 else fallback

    win_7 = history[-7:] if n >= 1 else [0.0]
    win_28 = history[-28:] if n >= 1 else [0.0]
    mean_7 = float(np.mean(win_7))
    std_7 = float(np.std(win_7))
    mean_28 = float(np.mean(win_28))
    std_28 = float(np.std(win_28))

    return [lag_1, lag_7, lag_14, lag_28, mean_7, std_7, mean_28, std_28]


def build_feature_row(d: date, history: list[float]) -> list[float]:
    """Combine calendar + lag/rolling features for a target date."""
    return calendar_features(d) + lag_rolling_features(history)
