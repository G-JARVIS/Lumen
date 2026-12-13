"""Rolling-origin time-series cross-validation for spending forecasters."""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from ml.data.simulator import generate_transactions
from ml.models.forecaster.baselines import (
    MovingAverageForecaster,
    SeasonalNaiveForecaster,
    _dense_daily_series,
)
from ml.models.forecaster.interface import DailySpendPoint, Forecaster
from ml.models.forecaster.lgbm_model import LightGBMForecaster
from ml.models.forecaster.sarima_model import SarimaForecaster
from ml.output_guard import standard_guard
from ml.registry.component_manifest import build_component_manifest, manifest_path

_REPO_ROOT = Path(__file__).resolve().parents[3]


def compute_smape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Symmetric Mean Absolute Percentage Error in percent (0-200)."""
    denom = np.abs(y_true) + np.abs(y_pred)
    num = 200.0 * np.abs(y_true - y_pred)
    ratio = np.where(denom > 0, num / np.maximum(denom, 1e-9), 0.0)
    return float(np.mean(ratio))


def compute_mase(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_train: np.ndarray,
    season_length: int = 7,
) -> float:
    """Mean Absolute Scaled Error scaled against in-sample 7-day seasonal naive MAE."""
    mae = float(np.mean(np.abs(y_true - y_pred)))
    if len(y_train) <= season_length:
        scale = float(np.mean(np.abs(np.diff(y_train)))) if len(y_train) > 1 else 1.0
    else:
        scale = float(np.mean(np.abs(y_train[season_length:] - y_train[:-season_length])))
    return mae / max(scale, 1.0)


def build_persona_daily_series(
    persona: str,
    *,
    days: int = 210,
    start_date: date = date(2026, 1, 1),
    seed: int = 101,
) -> tuple[list[DailySpendPoint], dict[str, list[DailySpendPoint]]]:
    """Generate dense daily total and per-category expense series from simulator."""
    txns = generate_transactions(persona=persona, days=days, start_date=start_date, seed=seed)
    total_by_day: dict[date, int] = defaultdict(int)
    cat_by_day: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))

    for t in txns:
        if t.txn_type != "expense":
            continue
        d = t.occurred_at.date()
        total_by_day[d] += t.amount_minor
        cat_by_day[t.category_hint][d] += t.amount_minor

    end_date = start_date + timedelta(days=days - 1)
    total_series: list[DailySpendPoint] = []
    cur = start_date
    while cur <= end_date:
        total_series.append(DailySpendPoint(day=cur, amount_minor=total_by_day.get(cur, 0)))
        cur += timedelta(days=1)

    cat_series: dict[str, list[DailySpendPoint]] = {}
    for cat, mapping in cat_by_day.items():
        pts: list[DailySpendPoint] = []
        cur = start_date
        while cur <= end_date:
            pts.append(DailySpendPoint(day=cur, amount_minor=mapping.get(cur, 0)))
            cur += timedelta(days=1)
        cat_series[cat] = pts

    return total_series, cat_series


def rolling_origin_cv(
    forecaster: Forecaster,
    series: list[DailySpendPoint],
    *,
    initial_train_days: int = 90,
    horizon: int = 30,
    step_days: int = 14,
) -> dict[str, float]:
    """Evaluate a Forecaster using strictly chronological rolling-origin splits."""
    days, values = _dense_daily_series(series)
    n = len(days)

    smapes: list[float] = []
    mases: list[float] = []
    coverages: list[float] = []
    latencies_ms: list[float] = []

    origin = initial_train_days
    while origin + horizon <= n:
        train_slice = [DailySpendPoint(day=days[i], amount_minor=values[i]) for i in range(origin)]
        y_train = np.asarray(values[:origin], dtype=float)
        y_true = np.asarray(values[origin : origin + horizon], dtype=float)

        t0 = time.perf_counter()
        fc = forecaster.forecast(train_slice, horizon)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        y_pred = np.asarray([p.point_minor for p in fc.points], dtype=float)
        p10 = np.asarray([p.p10_minor for p in fc.points], dtype=float)
        p90 = np.asarray([p.p90_minor for p in fc.points], dtype=float)

        smapes.append(compute_smape(y_true, y_pred))
        mases.append(compute_mase(y_true, y_pred, y_train))
        coverages.append(float(np.mean((y_true >= p10) & (y_true <= p90))))
        origin += step_days

    return {
        "folds": float(len(smapes)),
        "smape": float(np.mean(smapes)),
        "mase": float(np.mean(mases)),
        "coverage": float(np.mean(coverages)),
        "latency_ms": float(np.mean(latencies_ms)),
    }


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("forecaster_eval", argv, __doc__ or "")
    personas = [
        ("student", 101),
        ("salaried", 202),
        ("freelancer", 303),
    ]
    models: list[Forecaster] = [
        SeasonalNaiveForecaster(season_length=7),
        MovingAverageForecaster(window=28),
        LightGBMForecaster(),
        SarimaForecaster(),
    ]

    overall_rows: list[dict[str, Any]] = []
    persona_rows: list[dict[str, Any]] = []

    persona_data = {p: build_persona_daily_series(p, days=210, seed=seed) for p, seed in personas}

    for model in models:
        all_smape: list[float] = []
        all_mase: list[float] = []
        all_cov: list[float] = []
        all_lat: list[float] = []

        for p, _seed in personas:
            total_series, _ = persona_data[p]
            res = rolling_origin_cv(model, total_series)
            all_smape.append(res["smape"])
            all_mase.append(res["mase"])
            all_cov.append(res["coverage"])
            all_lat.append(res["latency_ms"])
            persona_rows.append({"model": model.model_name, "persona": p, **res})

        overall_rows.append(
            {
                "model": model.model_name,
                "smape": float(np.mean(all_smape)),
                "mase": float(np.mean(all_mase)),
                "coverage": float(np.mean(all_cov)),
                "latency_ms": float(np.mean(all_lat)),
            }
        )

    # Also evaluate category-level forecasts on salaried persona
    cat_rows: list[dict[str, Any]] = []
    _, salaried_cats = persona_data["salaried"]
    for cat in ("Food & Dining", "Groceries", "Transport"):
        if cat not in salaried_cats:
            continue
        for model in models:
            res = rolling_origin_cv(model, salaried_cats[cat])
            cat_rows.append({"category": cat, "model": model.model_name, **res})

    # Write ml/reports/forecaster_comparison.md
    report_lines = [
        "# Forecaster Model Comparison (Rolling-Origin Time-Series CV)",
        "",
        "- **Evaluation**: Rolling-origin CV (`initial_train=90d`, `step=14d`, `horizon=30d`, `7 folds/persona = 21 folds` across held-out simulator seeds `student=101`, `salaried=202`, `freelancer=303`).",
        "- **Target Interval Coverage (P10–P90)**: `80.0%`.",
        "",
        "## Overall (Mean Across 3 Personas, Total Daily Expense)",
        "",
        "| Model | sMAPE (%) | MASE | P10–P90 Coverage | Avg Latency (ms) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for r in overall_rows:
        report_lines.append(
            f"| `{r['model']}` | {r['smape']:.2f}% | {r['mase']:.4f} | "
            f"{r['coverage']*100:.1f}% | {r['latency_ms']:.1f} |"
        )

    report_lines.extend(
        [
            "",
            "## Per-Persona Breakdown",
            "",
            "| Persona | Model | sMAPE (%) | MASE | P10–P90 Coverage |",
            "| :--- | :--- | :---: | :---: | :---: |",
        ]
    )
    for r in persona_rows:
        report_lines.append(
            f"| `{r['persona']}` | `{r['model']}` | {r['smape']:.2f}% | "
            f"{r['mase']:.4f} | {r['coverage']*100:.1f}% |"
        )

    report_lines.extend(
        [
            "",
            "## Per-Category Breakdown (`salaried` persona)",
            "",
            "| Category | Model | sMAPE (%) | MASE | P10–P90 Coverage |",
            "| :--- | :--- | :---: | :---: | :---: |",
        ]
    )
    for r in cat_rows:
        report_lines.append(
            f"| {r['category']} | `{r['model']}` | {r['smape']:.2f}% | "
            f"{r['mase']:.4f} | {r['coverage']*100:.1f}% |"
        )

    report_path = _REPO_ROOT / "ml/reports/forecaster_comparison.md"
    guard.path(report_path).write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    guard.log_params(personas=",".join(f"{p}:{s}" for p, s in personas), history_days=210)
    guard.log_metrics({str(r["model"]): r for r in overall_rows}, prefix="overall")
    guard.log_metrics({f"{r['model']}.{r['persona']}": r for r in persona_rows}, prefix="persona")
    guard.log_metrics({f"{r['model']}.{r['category']}": r for r in cat_rows}, prefix="category")
    served = next(m for m in models if isinstance(m, LightGBMForecaster))
    measured = next(r for r in overall_rows if r["model"] == served.model_name)
    guard.write_manifest(
        manifest_path("forecaster"),
        build_component_manifest(
            component="forecaster",
            model_version=served.version,
            training="fitted_per_user",
            sources=[
                "ml/models/forecaster/lgbm_model.py",
                "ml/models/forecaster/features.py",
                "ml/models/forecaster/baselines.py",
            ],
            metrics={
                "smape_pct": measured["smape"],
                "mase": measured["mase"],
                "interval_coverage": measured["coverage"],
                "interval_coverage_target": 0.8,
                "latency_ms": measured["latency_ms"],
                "folds": sum(r["folds"] for r in persona_rows if r["model"] == served.model_name),
            },
            metrics_note="Rolling-origin cross-validation on 3 simulated spending histories.",
        ),
    )
    for r in overall_rows:
        print(
            f"{r['model']:22s} | sMAPE={r['smape']:6.2f}% | MASE={r['mase']:.4f} | "
            f"Cov={r['coverage']*100:5.1f}% | Lat={r['latency_ms']:5.1f}ms"
        )
    guard.finalize()


if __name__ == "__main__":
    main()
