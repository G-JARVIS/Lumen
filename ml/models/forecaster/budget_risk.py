"""Monte Carlo month-end budget exceedance risk estimator."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ml.models.forecaster.interface import ForecastResult

_Z_90 = 1.2815515655446004


@dataclass(frozen=True, slots=True)
class BudgetRiskEstimate:
    """Month-end budget exceedance probability and projected spend distribution."""

    spent_so_far_minor: int
    effective_budget_minor: int
    remaining_days: int
    projected_p10_minor: int
    projected_p50_minor: int
    projected_p90_minor: int
    exceed_probability: float
    risk_level: str
    low_data_confidence: bool


def _risk_level(prob: float) -> str:
    if prob >= 0.70:
        return "high"
    if prob >= 0.35:
        return "medium"
    return "low"


def estimate_budget_exceedance(
    *,
    spent_so_far_minor: int,
    effective_budget_minor: int,
    category_forecast: ForecastResult,
    n_simulations: int = 2000,
    seed: int = 42,
) -> BudgetRiskEstimate:
    """Run Monte Carlo over daily category P10/P50/P90 distributions to estimate budget risk."""
    remaining_days = len(category_forecast.points)
    if remaining_days == 0 or effective_budget_minor <= 0:
        exceeded = (
            1.0
            if effective_budget_minor > 0 and spent_so_far_minor > effective_budget_minor
            else 0.0
        )
        return BudgetRiskEstimate(
            spent_so_far_minor=spent_so_far_minor,
            effective_budget_minor=effective_budget_minor,
            remaining_days=remaining_days,
            projected_p10_minor=spent_so_far_minor,
            projected_p50_minor=spent_so_far_minor,
            projected_p90_minor=spent_so_far_minor,
            exceed_probability=exceeded,
            risk_level=_risk_level(exceeded),
            low_data_confidence=category_forecast.low_data_confidence,
        )

    rng = np.random.default_rng(seed)
    z = rng.standard_normal(size=(n_simulations, remaining_days))
    sim_remaining = np.zeros(n_simulations, dtype=float)

    for day_idx, pt in enumerate(category_forecast.points):
        p10 = float(pt.p10_minor)
        p50 = float(pt.p50_minor)
        p90 = float(pt.p90_minor)
        sigma_hi = max(0.0, (p90 - p50) / _Z_90)
        sigma_lo = max(0.0, (p50 - p10) / _Z_90)
        col = z[:, day_idx]
        day_samples = np.where(col >= 0.0, p50 + col * sigma_hi, p50 + col * sigma_lo)
        sim_remaining += np.maximum(0.0, day_samples)

    sim_totals = float(spent_so_far_minor) + sim_remaining
    exceed_prob = float(np.mean(sim_totals > float(effective_budget_minor)))
    q10, q50, q90 = np.quantile(sim_totals, [0.10, 0.50, 0.90])
    p10_i, p50_i, p90_i = sorted((int(round(q10)), int(round(q50)), int(round(q90))))

    return BudgetRiskEstimate(
        spent_so_far_minor=spent_so_far_minor,
        effective_budget_minor=effective_budget_minor,
        remaining_days=remaining_days,
        projected_p10_minor=p10_i,
        projected_p50_minor=p50_i,
        projected_p90_minor=p90_i,
        exceed_probability=round(exceed_prob, 4),
        risk_level=_risk_level(exceed_prob),
        low_data_confidence=category_forecast.low_data_confidence,
    )
