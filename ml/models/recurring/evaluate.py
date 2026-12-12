"""Synthetic evaluation for recurring payment detection and anomaly suppression."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from ml.models.anomaly.interface import AnomalyTxn
from ml.models.anomaly.zscore import RobustZScoreDetector
from ml.models.recurring.detector import RecurringDetector, should_suppress_amount_anomaly
from ml.models.recurring.interface import RecurringTxn
from ml.output_guard import standard_guard

_REPO_ROOT = Path(__file__).resolve().parents[3]
_REPORT_PATH = _REPO_ROOT / "ml/reports/recurring_evaluation.md"
_MODEL_CARD_PATH = _REPO_ROOT / "ml/model_cards/recurring.md"


def _simulate_recurring_benchmark(
    seed: int = 42,
) -> tuple[list[RecurringTxn], dict[str, tuple[str, date]]]:
    """Generate 14 months of subscriptions (with noise/edge cases) + non-recurring distractors."""
    rng = random.Random(seed)
    txns: list[RecurringTxn] = []
    ground_truth: dict[str, tuple[str, date]] = {}
    start = date(2025, 1, 1)

    # 1. Fixed monthly with aliases (Netflix)
    aliases = ["NETFLIX.COM", "NETFLIX INDIA", "NFLX"]
    for m in range(12):
        d = start + timedelta(days=m * 30 + rng.randint(-1, 1))
        txns.append(
            RecurringTxn(
                datetime(d.year, d.month, d.day, 10, 0, tzinfo=UTC), 64_900, aliases[m % 3]
            )
        )
    ground_truth["netflix"] = ("monthly", d + timedelta(days=30))

    # 2. Monthly with price hike (Spotify: 119 -> 149)
    for m in range(12):
        d = start + timedelta(days=m * 30 + 4 + rng.randint(-1, 1))
        amt = 11_900 if m < 8 else 14_900
        txns.append(
            RecurringTxn(datetime(d.year, d.month, d.day, 9, 0, tzinfo=UTC), amt, "SPOTIFY")
        )
    ground_truth["spotify"] = ("monthly", d + timedelta(days=30))

    # 3. Variable monthly utility bill (BESCOM)
    for m in range(12):
        d = start + timedelta(days=m * 30 + 10 + rng.randint(-2, 2))
        amt = rng.randint(110_000, 175_000)
        txns.append(
            RecurringTxn(datetime(d.year, d.month, d.day, 11, 0, tzinfo=UTC), amt, "BESCOM")
        )
    ground_truth["bescom"] = ("monthly", d + timedelta(days=30))

    # 4. Monthly with 1 missed month (Cult.fit)
    for m in range(12):
        if m == 6:
            continue
        d = start + timedelta(days=m * 30 + 14)
        txns.append(
            RecurringTxn(datetime(d.year, d.month, d.day, 8, 0, tzinfo=UTC), 150_000, "CULT.FIT")
        )
    ground_truth["cult.fit"] = ("monthly", d + timedelta(days=30))

    # 5. Weekly subscription
    for w in range(40):
        d = start + timedelta(days=w * 7 + rng.randint(-1, 1))
        txns.append(
            RecurringTxn(datetime(d.year, d.month, d.day, 18, 0, tzinfo=UTC), 29_900, "WEEKLY BOX")
        )
    ground_truth["weekly box"] = ("weekly", d + timedelta(days=7))

    # 6. Yearly subscription with 2 occurrences (Amazon Prime)
    y1 = date(2025, 2, 10)
    y2 = date(2026, 2, 11)
    txns.append(
        RecurringTxn(
            datetime(y1.year, y1.month, y1.day, 12, 0, tzinfo=UTC), 149_900, "AMAZON PRIME"
        )
    )
    txns.append(
        RecurringTxn(
            datetime(y2.year, y2.month, y2.day, 12, 0, tzinfo=UTC), 149_900, "AMAZON PRIME"
        )
    )
    ground_truth["amazon prime"] = ("yearly", y2 + timedelta(days=365))

    # Distractors (non-recurring): daily coffee shop + irregular shopping
    for day_off in range(0, 120, 2):
        d = start + timedelta(days=day_off)
        txns.append(
            RecurringTxn(
                datetime(d.year, d.month, d.day, 9, 30, tzinfo=UTC),
                rng.randint(15_000, 35_000),
                "CHAI POINT",
            )
        )
    for day_off in (12, 47, 105, 199):
        d = start + timedelta(days=day_off)
        txns.append(
            RecurringTxn(
                datetime(d.year, d.month, d.day, 16, 0, tzinfo=UTC),
                rng.randint(80_000, 350_000),
                "MYNTRA",
            )
        )
    return txns, ground_truth


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("recurring_eval", argv, __doc__ or "")
    detector = RecurringDetector()
    all_tp = 0
    all_fp = 0
    all_fn = 0
    date_errors: list[float] = []

    for seed in range(100, 130):
        txns, gt = _simulate_recurring_benchmark(seed=seed)
        detected = detector.detect(txns)
        det_map = {c.merchant_norm: c for c in detected}

        for m, (gt_interval, gt_next) in gt.items():
            if m in det_map and det_map[m].interval == gt_interval:
                all_tp += 1
                date_errors.append(abs((det_map[m].expected_next_date - gt_next).days))
            else:
                all_fn += 1
        for m in det_map:
            if m not in gt:
                all_fp += 1

    precision = all_tp / max(all_tp + all_fp, 1)
    recall = all_tp / max(all_tp + all_fn, 1)
    mae_days = float(np.mean(date_errors)) if date_errors else 0.0

    print(
        f"Recurring Synthetic Eval (30 users): Precision={precision:.4f} | "
        f"Recall={recall:.4f} | Next-Date MAE={mae_days:.2f} days"
    )

    # Demonstrate Addition 4: Rent suppressed vs changed subscription price flagged
    rent_hist = [
        AnomalyTxn(
            f"r-{i}",
            datetime(2026, i + 1, 5, 10, 0, tzinfo=UTC),
            1_800_000,
            "rent",
            "Housing & Rent",
        )
        for i in range(5)
    ]
    rent_cands = detector.detect(
        [RecurringTxn(t.occurred_at, t.amount_minor, t.merchant_norm) for t in rent_hist]
    )
    supp_rent, supp_reason = should_suppress_amount_anomaly(
        merchant_norm="rent",
        amount_minor=1_800_000,
        occurred_date=date(2026, 6, 5),
        recurring_candidates=rent_cands,
    )
    sub_cands = detector.detect(
        [
            RecurringTxn(datetime(2026, m, 10, 10, 0, tzinfo=UTC), 49_900, "netflix")
            for m in range(1, 6)
        ]
    )
    supp_hike, hike_reason = should_suppress_amount_anomaly(
        merchant_norm="netflix",
        amount_minor=99_900,
        occurred_date=date(2026, 6, 10),
        recurring_candidates=sub_cands,
    )
    z_hike = RobustZScoreDetector().score(
        AnomalyTxn(
            "n-6", datetime(2026, 6, 10, 10, 0, tzinfo=UTC), 99_900, "netflix", "Entertainment"
        ),
        [
            AnomalyTxn(
                f"n-{m}",
                datetime(2026, m, 10, 10, 0, tzinfo=UTC),
                49_900,
                "netflix",
                "Entertainment",
            )
            for m in range(1, 6)
        ],
    )
    print(f"Addition 4 Rent suppression: suppressed={supp_rent}, reason={supp_reason}")
    print(
        f"Addition 4 Subscription price hike (₹499->₹999): suppressed={supp_hike}, reason={hike_reason}, z_flagged={z_hike.is_flagged}"
    )

    guard.path(_REPORT_PATH).write_text(
        "\n".join(
            [
                "# Recurring Payment Detection Evaluation (**Synthetic Only**)",
                "",
                "> **Note**: `ml/data/raw/moneydata/` is not present; real-data validation is deferred. Results below are **synthetic only** across 30 simulated users with noisy dates, merchant aliases (`NETFLIX.COM`/`NETFLIX INDIA`/`NFLX`), price hikes, missed months, variable utility bills, yearly 2-occurrence subscriptions, and daily coffee-shop distractors.",
                "",
                "| Benchmark | Precision | Recall | Next-Date MAE (Days) |",
                "| :--- | :---: | :---: | :---: |",
                f"| Simulated Subscriptions (30 users, Synthetic Only) | {precision*100:.1f}% | {recall*100:.1f}% | {mae_days:.2f} |",
                "| MoneyData (Real) | N/A | N/A | N/A (deferred) |",
                "",
                "## Recurring + Anomaly Integration Examples",
                f"- **Rent suppressed**: `rent` ₹18,000 on expected cycle → `suppressed={supp_rent}`",
                f"- **Subscription price hike flagged**: `netflix` ₹499 → ₹999 → `suppressed={supp_hike}`, reason=`{hike_reason}`, `z_flagged={z_hike.is_flagged}`",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    guard.log_params(benchmark_seeds="100-129", config="ml/config/recurring_thresholds.yaml")
    guard.log_data(_REPO_ROOT / "ml/config/recurring_thresholds.yaml")
    guard.log_metrics({"precision": precision, "recall": recall, "next_date_mae_days": mae_days})
    guard.path(_MODEL_CARD_PATH).write_text(
        "\n".join(
            [
                "# Model Card: Lumen Recurring Payment Detector (**Algorithmic, Synthetic Eval Only**)",
                "",
                "- **Method**: Deterministic + statistical regularity algorithm (`RecurringDetector`), **not deep learning**.",
                "- **Config Version**: `ml/config/recurring_thresholds.yaml` v`1.0`.",
                "- **Minimum Occurrences**: `3` for weekly/monthly/quarterly; **`2` for yearly** (with tight `<= 5%` amount CV and `±15d` interval tolerance, since 3+ years of history is rarely present).",
                "- **Edge Cases Handled**: Merchant aliases via `extract_merchant()`, price changes (recent 3-occurrence CV), missed/late months (`2x` gap tolerance), variable utility bills (CV up to `35%`), and daily frequent non-recurring merchants (filtered by `median_gap >= 4.0d`).",
                "",
                "## Evaluation (**Synthetic Only**)",
                f"- **30 simulated users**: Precision = **{precision*100:.1f}%**, Recall = **{recall*100:.1f}%**, Next-date MAE = **{mae_days:.2f} days**.",
                "- **Known Limitations**: Real-data validation on MoneyData is deferred (`ml/data/raw/moneydata/` missing). Irregular bi-monthly or ad-hoc annual renewals with >15d drift may be missed.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    guard.finalize()


if __name__ == "__main__":
    main()
