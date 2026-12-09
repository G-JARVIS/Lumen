from datetime import date, timedelta

from ml.models.forecaster.baselines import MovingAverageForecaster, SeasonalNaiveForecaster
from ml.models.forecaster.budget_risk import estimate_budget_exceedance
from ml.models.forecaster.evaluate import build_persona_daily_series, rolling_origin_cv
from ml.models.forecaster.interface import DailySpendPoint
from ml.models.forecaster.lgbm_model import LightGBMForecaster


def test_cold_start_policy_flags_low_data_confidence() -> None:
    short_series = [
        DailySpendPoint(day=date(2026, 11, 1) + timedelta(days=i), amount_minor=50_000)
        for i in range(30)
    ]
    fc = LightGBMForecaster().forecast(short_series, horizon=14)
    assert fc.low_data_confidence is True
    assert fc.history_days == 30
    assert len(fc.points) == 14
    for pt in fc.points:
        assert isinstance(pt.p10_minor, int)
        assert isinstance(pt.p50_minor, int)
        assert isinstance(pt.p90_minor, int)
        assert 0 <= pt.p10_minor <= pt.p50_minor <= pt.p90_minor


def test_lgbm_beats_seasonal_naive_on_heldout_simulator_persona() -> None:
    total_series, _ = build_persona_daily_series("salaried", days=210, seed=202)
    naive_res = rolling_origin_cv(
        SeasonalNaiveForecaster(), total_series, initial_train_days=90, horizon=30, step_days=14
    )
    lgbm_res = rolling_origin_cv(
        LightGBMForecaster(), total_series, initial_train_days=90, horizon=30, step_days=14
    )
    assert lgbm_res["mase"] < naive_res["mase"]
    assert 0.55 <= lgbm_res["coverage"] <= 0.95


def test_monte_carlo_budget_risk_probability_and_monotonicity() -> None:
    series = [
        DailySpendPoint(day=date(2026, 9, 1) + timedelta(days=i), amount_minor=40_000)
        for i in range(70)
    ]
    fc = MovingAverageForecaster(window=28).forecast(series, horizon=10)

    low_risk = estimate_budget_exceedance(
        spent_so_far_minor=100_000,
        effective_budget_minor=5_000_000,
        category_forecast=fc,
    )
    high_risk = estimate_budget_exceedance(
        spent_so_far_minor=450_000,
        effective_budget_minor=500_000,
        category_forecast=fc,
    )
    assert 0.0 <= low_risk.exceed_probability <= 1.0
    assert high_risk.exceed_probability > low_risk.exceed_probability
    assert (
        high_risk.projected_p10_minor
        <= high_risk.projected_p50_minor
        <= high_risk.projected_p90_minor
    )
