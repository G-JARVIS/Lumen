"""Time-split + user-split evaluation for anomaly detectors (equal-budget, event-level, frugal)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.preprocessing import StandardScaler
import yaml

from ml.data.simulator import ALL_ANOMALY_TYPES, Persona, generate_transactions
from ml.features.text import normalize_text
from ml.models.anomaly.combined import CombinedAnomalyDetector
from ml.models.anomaly.interface import (
    AnomalyDetector,
    AnomalyTxn,
    load_anomaly_thresholds,
)
from ml.models.anomaly.isolation_forest import IsolationForestDetector, extract_features
from ml.models.anomaly.rules import DuplicateChargeDetector
from ml.models.anomaly.velocity import VelocityBurstDetector
from ml.models.anomaly.zscore import RobustZScoreDetector

_REPO_ROOT = Path(__file__).resolve().parents[3]
_THRESHOLDS_PATH = _REPO_ROOT / "ml/config/anomaly_thresholds.yaml"
_CREDITCARD_PATH = _REPO_ROOT / "ml/data/raw/creditcard/creditcard.csv"
_REPORT_PATH = _REPO_ROOT / "ml/reports/anomaly_comparison.md"
_MODEL_CARD_PATH = _REPO_ROOT / "ml/model_cards/anomaly.md"
_ARTIFACT_PATH = _REPO_ROOT / "ml/artifacts/anomaly/iforest_v1.joblib"

_TRAIN_ANOMALY_TYPES = ("amount_spike", "odd_hour")
_PERSONAS = (Persona.STUDENT, Persona.SALARIED, Persona.FREELANCER)


def _wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n <= 0:
        return float("nan"), float("nan")
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def _to_anomaly_txns(sim_txns: list[Any], prefix: str) -> list[tuple[AnomalyTxn, bool, str | None]]:
    out: list[tuple[AnomalyTxn, bool, str | None]] = []
    for idx, t in enumerate(sim_txns):
        if t.txn_type != "expense":
            continue
        norm = normalize_text(t.merchant_canonical or t.merchant_raw)
        atxn = AnomalyTxn(
            txn_id=f"{prefix}-{idx}",
            occurred_at=t.occurred_at,
            amount_minor=t.amount_minor,
            merchant_norm=norm,
            category=t.category_hint,
            wallet_type=t.wallet_type,
            txn_type=t.txn_type,
        )
        out.append((atxn, bool(t.is_anomaly), t.anomaly_type))
    return out


def _generate_user_cohort(
    *,
    users_per_persona: int,
    seed_base: int,
    eval_anomaly_types: tuple[str, ...],
) -> list[dict[str, Any]]:
    """Generate users with 60d normal baseline + 30d evaluation window (chronological)."""
    cohort: list[dict[str, Any]] = []
    start = date(2026, 1, 1)
    cutoff = start + timedelta(days=60)

    for p_idx, persona in enumerate(_PERSONAS):
        for u_idx in range(users_per_persona):
            seed = seed_base + p_idx * 1000 + u_idx
            base_raw = generate_transactions(
                persona=persona,
                days=60,
                start_date=start,
                seed=seed,
                inject_anomalies=False,
            )
            eval_raw = generate_transactions(
                persona=persona,
                days=30,
                start_date=cutoff,
                seed=seed + 500_000,
                inject_anomalies=True,
                anomaly_types=eval_anomaly_types,
                anomaly_rate=0.06,
            )
            cohort.append(
                {
                    "user_id": f"{persona.value}_{u_idx}",
                    "persona": persona.value,
                    "baseline": _to_anomaly_txns(base_raw, f"b_{seed}"),
                    "eval": _to_anomaly_txns(eval_raw, f"e_{seed}"),
                }
            )
    return cohort


def _score_cohort(
    detector: AnomalyDetector,
    cohort: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Score every user's 30d eval window keeping injected anomalies out of normal baseline."""
    user_results: list[dict[str, Any]] = []
    for user in cohort:
        baseline_history: list[AnomalyTxn] = [t for t, _, _ in user["baseline"]]
        recent_anom_window: list[AnomalyTxn] = []
        scores: list[float] = []
        flags: list[bool] = []
        labels: list[int] = []
        anom_types: list[str | None] = []
        days_list: list[date] = []
        reasons_list: list[tuple[str, ...]] = []
        txns_list: list[AnomalyTxn] = []

        for atxn, is_anom, atype in user["eval"]:
            # Keep recent 24h transactions (including bursts) visible for velocity/dup,
            # while excluding injected anomalies from long-term normal baselines.
            recent_anom_window = [
                x for x in recent_anom_window
                if 0 <= (atxn.occurred_at - x.occurred_at).total_seconds() <= 86400
            ]
            combined_hist = sorted(
                baseline_history + recent_anom_window,
                key=lambda x: x.occurred_at,
            )
            res = detector.score(atxn, combined_hist)
            scores.append(res.score)
            flags.append(res.is_flagged)
            labels.append(1 if is_anom else 0)
            anom_types.append(atype)
            days_list.append(atxn.occurred_at.date())
            reasons_list.append(res.reasons)
            txns_list.append(atxn)
            if not is_anom:
                baseline_history.append(atxn)
            else:
                recent_anom_window.append(atxn)

        user_results.append(
            {
                "user_id": user["user_id"],
                "scores": np.asarray(scores, dtype=float),
                "flags": np.asarray(flags, dtype=bool),
                "labels": np.asarray(labels, dtype=int),
                "anom_types": anom_types,
                "days": days_list,
                "reasons": reasons_list,
                "txns": txns_list,
            }
        )
    return user_results


def _tune_quantile_threshold(user_results: list[dict[str, Any]], budget_pct: float) -> float:
    all_scores = np.concatenate([u["scores"] for u in user_results])
    thr = float(np.quantile(all_scores, 1.0 - budget_pct))
    return max(round(thr, 6), 1e-6)


def _group_events(u: dict[str, Any]) -> list[tuple[str, list[int]]]:
    """Group injected anomaly rows into events (consecutive burst_small on same day = 1 event)."""
    events: list[tuple[str, list[int]]] = []
    i = 0
    n = len(u["labels"])
    while i < n:
        if u["labels"][i] != 1:
            i += 1
            continue
        atype = u["anom_types"][i] or "unknown"
        if atype == "burst_small":
            grp = [i]
            j = i + 1
            while j < n and u["labels"][j] == 1 and u["anom_types"][j] == "burst_small" and u["days"][j] == u["days"][i]:
                grp.append(j)
                j += 1
            events.append((atype, grp))
            i = j
        else:
            events.append((atype, [i]))
            i += 1
    return events


def _summarize_at_threshold(
    user_results: list[dict[str, Any]],
    *,
    threshold: float | None = None,
    budget_pct: float = 0.02,
    daily_cap: int = 2,
    n_bootstrap: int = 300,
    seed: int = 42,
) -> dict[str, Any]:
    all_scores = np.concatenate([u["scores"] for u in user_results])
    all_labels = np.concatenate([u["labels"] for u in user_results])
    if threshold is None:
        all_flags = np.concatenate([u["flags"] for u in user_results])
    else:
        all_flags = all_scores >= threshold

    prevalence = float(np.mean(all_labels))
    pr_auc = float(average_precision_score(all_labels, all_scores))

    rng = np.random.default_rng(seed)
    boot_aucs: list[float] = []
    n_users = len(user_results)
    for _ in range(n_bootstrap):
        idx = rng.integers(0, n_users, size=n_users)
        b_scores = np.concatenate([user_results[i]["scores"] for i in idx])
        b_labels = np.concatenate([user_results[i]["labels"] for i in idx])
        if np.sum(b_labels) > 0:
            boot_aucs.append(float(average_precision_score(b_labels, b_scores)))
    ci_lo, ci_hi = np.quantile(boot_aucs, [0.025, 0.975])

    prec_at_k_list: list[float] = []
    fp_per_user_month: list[float] = []
    suppressed_true_by_cap = 0

    row_tp: dict[str, int] = defaultdict(int)
    row_tot: dict[str, int] = defaultdict(int)
    evt_tp: dict[str, int] = defaultdict(int)
    evt_tot: dict[str, int] = defaultdict(int)

    for u in user_results:
        scores = u["scores"]
        labels = u["labels"]
        flags = u["flags"] if threshold is None else (scores >= threshold)

        k = max(1, math.ceil(budget_pct * len(scores)))
        top_idx = np.argsort(scores)[::-1][:k]
        prec_at_k_list.append(float(np.mean(labels[top_idx])))
        fp_per_user_month.append(float(np.sum(flags & (labels == 0))))

        day_counts: dict[date, int] = defaultdict(int)
        for i in np.argsort(scores)[::-1]:
            if not flags[i]:
                continue
            d = u["days"][i]
            if day_counts[d] < daily_cap:
                day_counts[d] += 1
            elif labels[i] == 1:
                suppressed_true_by_cap += 1

        for i, atype in enumerate(u["anom_types"]):
            if labels[i] == 1 and atype is not None:
                row_tot[atype] += 1
                if flags[i]:
                    row_tp[atype] += 1

        for atype, grp in _group_events(u):
            evt_tot[atype] += 1
            if any(flags[idx] for idx in grp):
                evt_tp[atype] += 1

    total_true_rows = int(np.sum(all_labels == 1))
    total_tp_rows = int(np.sum(all_flags & (all_labels == 1)))
    row_recall = total_tp_rows / max(total_true_rows, 1)

    total_true_evts = sum(evt_tot.values())
    total_tp_evts = sum(evt_tp.values())
    event_recall = total_tp_evts / max(total_true_evts, 1)

    per_type_row: dict[str, tuple[float, float, float, int, int]] = {}
    per_type_evt: dict[str, tuple[float, float, float, int, int]] = {}
    for atype in ALL_ANOMALY_TYPES:
        rk, rn = row_tp[atype], row_tot[atype]
        r_lo, r_hi = _wilson_ci(rk, rn)
        per_type_row[atype] = (rk / rn if rn > 0 else 0.0, r_lo, r_hi, rk, rn)

        ek, en = evt_tp[atype], evt_tot[atype]
        e_lo, e_hi = _wilson_ci(ek, en)
        per_type_evt[atype] = (ek / en if en > 0 else 0.0, e_lo, e_hi, ek, en)

    macro_row_recall = float(np.mean([v[0] for v in per_type_row.values()]))
    macro_evt_recall = float(np.mean([v[0] for v in per_type_evt.values()]))

    return {
        "prevalence": prevalence,
        "pr_auc": pr_auc,
        "pr_auc_ci_lo": float(ci_lo),
        "pr_auc_ci_hi": float(ci_hi),
        "precision_at_k": float(np.mean(prec_at_k_list)),
        "row_recall": row_recall,
        "event_recall": event_recall,
        "macro_row_recall": macro_row_recall,
        "macro_evt_recall": macro_evt_recall,
        "flag_rate": float(np.mean(all_flags)),
        "fp_per_user_month": float(np.mean(fp_per_user_month)),
        "cap_suppressed_true": suppressed_true_by_cap,
        "total_true_rows": total_true_rows,
        "cap_suppression_pct": 100.0 * suppressed_true_by_cap / max(total_true_rows, 1),
        "per_type_row": per_type_row,
        "per_type_evt": per_type_evt,
    }


def _recall_at_precision(y_true: np.ndarray, scores: np.ndarray, target_prec: float) -> str:
    prec, rec, _ = precision_recall_curve(y_true, scores)
    valid = rec[prec >= target_prec]
    if len(valid) == 0:
        return "not reachable"
    best = float(np.max(valid))
    if best <= 0.0:
        return "not reachable"
    return f"{best * 100:.1f}%"


def run_creditcard_benchmark() -> tuple[float, list[dict[str, str]]]:
    df = pd.read_csv(_CREDITCARD_PATH).sort_values("Time").reset_index(drop=True)
    split_idx = int(len(df) * 0.70)
    train_df, test_df = df.iloc[:split_idx], df.iloc[split_idx:]

    feature_cols = [c for c in df.columns if c not in ("Time", "Class")]
    scaler = StandardScaler()
    x_train_all = scaler.fit_transform(train_df[feature_cols].to_numpy(dtype=float))
    y_train_all = train_df["Class"].to_numpy(dtype=int)
    x_test = scaler.transform(test_df[feature_cols].to_numpy(dtype=float))
    y_test = test_df["Class"].to_numpy(dtype=int)
    prevalence = float(np.mean(y_test))

    iforest = IsolationForest(n_estimators=100, contamination="auto", random_state=42, n_jobs=-1)
    iforest.fit(x_train_all[y_train_all == 0])
    if_scores = -iforest.decision_function(x_test)

    lr = LogisticRegression(max_iter=500, class_weight="balanced", random_state=42)
    lr.fit(x_train_all, y_train_all)
    lr_scores = lr.predict_proba(x_test)[:, 1]

    rows = []
    for name, scores, note in [
        ("Isolation Forest (Unsupervised)", if_scores, "Normal train rows only; PCA V1-V28 + Amount"),
        ("Logistic Regression (Supervised baseline)", lr_scores, "Supervised reference on PCA features"),
    ]:
        rows.append(
            {
                "model": name,
                "pr_auc": f"{float(average_precision_score(y_test, scores)):.4f}",
                "rec_50": _recall_at_precision(y_test, scores, 0.50),
                "rec_80": _recall_at_precision(y_test, scores, 0.80),
                "notes": note,
            }
        )
    return prevalence, rows


class _DisabledIfDetector:
    model_name = "disabled_if"

    def score(self, target: AnomalyTxn, history: list[AnomalyTxn]) -> Any:
        from ml.models.anomaly.interface import AnomalyScore

        return AnomalyScore(
            score=0.0,
            is_flagged=False,
            severity="low",
            anomaly_reason_type="normal",
            reasons=(),
            contributions={},
            low_confidence=False,
            config_version="1.0",
        )


def main() -> None:
    base_cfg = load_anomaly_thresholds()

    train_users = _generate_user_cohort(
        users_per_persona=10, seed_base=10_000, eval_anomaly_types=_TRAIN_ANOMALY_TYPES
    )
    val_users = _generate_user_cohort(
        users_per_persona=10, seed_base=20_000, eval_anomaly_types=ALL_ANOMALY_TYPES
    )
    test_users = _generate_user_cohort(
        users_per_persona=30, seed_base=30_000, eval_anomaly_types=ALL_ANOMALY_TYPES
    )

    # Fit Isolation Forest ONLY on normal transactions from train users
    normal_feats: list[np.ndarray] = []
    for u in train_users:
        hist: list[AnomalyTxn] = []
        for atxn, is_anom, _ in u["baseline"] + u["eval"]:
            if not is_anom:
                vec, _, _, _ = extract_features(
                    atxn, hist, min_category_txns=base_cfg.cold_start_min_category_txns
                )
                normal_feats.append(vec)
                hist.append(atxn)
    if_det_base = IsolationForestDetector(thresholds=base_cfg).fit(np.vstack(normal_feats))

    z_det_base = RobustZScoreDetector(thresholds=base_cfg)
    dup_det_base = DuplicateChargeDetector(thresholds=base_cfg)
    vel_det_base = VelocityBurstDetector(thresholds=base_cfg)

    # Tune component thresholds on validation users at 2% equal budget (and check 1% budget)
    val_z = _score_cohort(z_det_base, val_users)
    val_if = _score_cohort(if_det_base, val_users)
    val_vel = _score_cohort(vel_det_base, val_users)

    # For zscore, tune raw z threshold at ~1% so union stays <= 2%
    val_z_raw_max = [
        {"scores": np.asarray([u["scores"][i] * base_cfg.zscore_threshold * 1.5 for i in range(len(u["scores"]))])}
        for u in val_z
    ]
    tuned_z_thr = round(_tune_quantile_threshold(val_z_raw_max, 0.008), 2)
    tuned_if_thr = round(_tune_quantile_threshold(val_if, 0.008), 4)
    tuned_vel_thr = 3.0  # >= 3 txns in 60 min

    tuned_cfg = replace(
        base_cfg,
        zscore_threshold=tuned_z_thr,
        isolation_forest_threshold=tuned_if_thr,
        velocity_threshold=tuned_vel_thr,
        combined_threshold=0.50,
    )
    _THRESHOLDS_PATH.write_text(
        yaml.safe_dump(
            {
                "version": tuned_cfg.version,
                "tuned_on": "validation_users_only",
                "cold_start_min_category_txns": tuned_cfg.cold_start_min_category_txns,
                "alert_budget_pct": tuned_cfg.alert_budget_pct,
                "daily_alert_cap_per_user": tuned_cfg.daily_alert_cap_per_user,
                "target_fp_per_user_month": tuned_cfg.target_fp_per_user_month,
                "duplicate_window_minutes": tuned_cfg.duplicate_window_minutes,
                "zscore_threshold": tuned_cfg.zscore_threshold,
                "isolation_forest_threshold": tuned_cfg.isolation_forest_threshold,
                "velocity_threshold": tuned_cfg.velocity_threshold,
                "combined_threshold": tuned_cfg.combined_threshold,
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    if_det_tuned = IsolationForestDetector(thresholds=tuned_cfg)
    if_det_tuned._forest = if_det_base._forest
    if_det_tuned._feat_mean = if_det_base._feat_mean
    if_det_tuned._feat_std = if_det_base._feat_std
    if_det_tuned._fitted = True
    if_det_tuned.save(_ARTIFACT_PATH)

    z_det = RobustZScoreDetector(thresholds=tuned_cfg)
    dup_det = DuplicateChargeDetector(thresholds=tuned_cfg)
    vel_det = VelocityBurstDetector(thresholds=tuned_cfg)
    comb_full = CombinedAnomalyDetector(
        zscore_detector=z_det,
        iforest_detector=if_det_tuned,
        duplicate_detector=dup_det,
        velocity_detector=vel_det,
        thresholds=tuned_cfg,
    )
    comb_frugal = CombinedAnomalyDetector(
        zscore_detector=z_det,
        iforest_detector=_DisabledIfDetector(),  # type: ignore[arg-type]
        duplicate_detector=dup_det,
        velocity_detector=vel_det,
        thresholds=tuned_cfg,
    )

    methods: list[tuple[str, AnomalyDetector]] = [
        ("a. Robust Z-Score (Median/MAD)", z_det),
        ("b. Isolation Forest (Engineered)", if_det_tuned),
        ("c. Duplicate Charge Rule", dup_det),
        ("d. Velocity Burst Detector", vel_det),
        ("e. Frugal Union (Z + Dup + Vel)", comb_frugal),
        ("f. Full Union (Z + IF + Dup + Vel)", comb_full),
    ]

    val_scores_map = {name: _score_cohort(det, val_users) for name, det in methods}
    test_scores_map = {name: _score_cohort(det, test_users) for name, det in methods}

    # Equal-budget thresholds on validation users at 1% and 2%
    eq_1pct: list[tuple[str, dict[str, Any]]] = []
    eq_2pct: list[tuple[str, dict[str, Any]]] = []
    tuned_union_res: list[tuple[str, dict[str, Any]]] = []

    for name, _ in methods:
        thr_1 = _tune_quantile_threshold(val_scores_map[name], 0.01)
        thr_2 = _tune_quantile_threshold(val_scores_map[name], 0.02)
        eq_1pct.append((name, _summarize_at_threshold(test_scores_map[name], threshold=thr_1, budget_pct=0.01)))
        eq_2pct.append((name, _summarize_at_threshold(test_scores_map[name], threshold=thr_2, budget_pct=0.02)))
        tuned_union_res.append((name, _summarize_at_threshold(test_scores_map[name], threshold=None, budget_pct=0.02)))

    prevalence = eq_2pct[0][1]["prevalence"]
    print(f"Held-out Test Prevalence: {prevalence*100:.2f}% (90 users, 30/persona)\n")
    print("=== EQUAL-BUDGET 2% COMPARISON (Validation-Tuned Quantile Thresholds) ===")
    for name, s in eq_2pct:
        print(
            f"{name:35s} | PR-AUC={s['pr_auc']:.4f} [{s['pr_auc_ci_lo']:.4f},{s['pr_auc_ci_hi']:.4f}] | "
            f"Flag={s['flag_rate']*100:.2f}% | RowRec={s['row_recall']*100:.1f}% | "
            f"EvtRec={s['event_recall']*100:.1f}% | MacroEvt={s['macro_evt_recall']*100:.1f}% | "
            f"FP/u/mo={s['fp_per_user_month']:.2f}"
        )

    print("\n=== NATIVE UNION THRESHOLD COMPARISON ===")
    for name, s in tuned_union_res:
        print(
            f"{name:35s} | Flag={s['flag_rate']*100:.2f}% | RowRec={s['row_recall']*100:.1f}% | "
            f"EvtRec={s['event_recall']*100:.1f}% | MacroEvt={s['macro_evt_recall']*100:.1f}% | "
            f"FP/u/mo={s['fp_per_user_month']:.2f}"
        )

    # 10 concrete explanation examples from Full Union on held-out test users
    examples: list[str] = []
    full_res = test_scores_map["f. Full Union (Z + IF + Dup + Vel)"]
    seen_types: set[str] = set()
    fp_examples: list[str] = []
    tp_examples: list[str] = []
    for u in full_res:
        for i, flagged in enumerate(u["flags"]):
            if not flagged:
                continue
            txn = u["txns"][i]
            reasons = "; ".join(u["reasons"][i])
            assert reasons, "Flagged transaction missing human-readable reason!"
            is_tp = u["labels"][i] == 1
            atype = u["anom_types"][i] or "normal"
            line = (
                f"- `[{'TP:' + atype if is_tp else 'FP'}]` user=`{u['user_id']}` "
                f"amt=`₹{txn.amount_minor/100:,.0f}` merch=`{txn.merchant_norm}` "
                f"hour=`{txn.occurred_at.strftime('%H:%M')}` -> **{reasons}**"
            )
            if is_tp and (atype not in seen_types or len(tp_examples) < 7):
                seen_types.add(atype)
                if len(tp_examples) < 7:
                    tp_examples.append(line)
            elif not is_tp and len(fp_examples) < 3:
                fp_examples.append(line)
        if len(tp_examples) >= 7 and len(fp_examples) >= 3:
            break
    examples = tp_examples + fp_examples
    print("\n=== 10 EXPLANATION EXAMPLES (HELD-OUT TEST USERS) ===")
    for ex in examples:
        print(ex)

    cc_prev, cc_rows = run_creditcard_benchmark()

    # Write ml/reports/anomaly_comparison.md
    lines = [
        "# Anomaly Detection Comparison (**Synthetic Only** + Credit-Card Benchmark)",
        "",
        f"> **Synthetic-Only Notice**: All simulator metrics below are **synthetic only** (`90` held-out test users = `30` per persona across `student`, `salaried`, `freelancer`; `60d` normal baseline + `30d` time-split eval; **anomaly prevalence = {prevalence*100:.2f}%**).",
        f"> **Thresholds (Validation-Tuned Only)**: `zscore_threshold={tuned_cfg.zscore_threshold}`, `isolation_forest_threshold={tuned_cfg.isolation_forest_threshold}`, `velocity_threshold={tuned_cfg.velocity_threshold}`, `daily_alert_cap_per_user={tuned_cfg.daily_alert_cap_per_user}`.",
        "> **Precision@k definition**: Top `k` (`1%` or `2%`) of transactions per user-month ranked by anomaly score.",
        "> **Frugal Rule Check**: Compare `e. Frugal Union (Z + Dup + Vel)` vs `f. Full Union (Z + IF + Dup + Vel)` — if `f` is within the 95% user-bootstrap CI of `e`, the simpler frugal subset is preferred.",
        "",
        "## 1. Equal-Budget Comparison at **2% Flag Rate** (Synthetic Only, Prevalence = {:.2f}%)".format(prevalence * 100),
        "",
        "| Method | PR-AUC (95% User-Bootstrap CI) | Flag Rate | P@2% | Row Recall | Event Recall | Macro Event Recall | FP / User / Month |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for name, s in eq_2pct:
        lines.append(
            f"| `{name}` | {s['pr_auc']:.4f} ({s['pr_auc_ci_lo']:.4f}–{s['pr_auc_ci_hi']:.4f}) | "
            f"{s['flag_rate']*100:.2f}% | {s['precision_at_k']*100:.1f}% | "
            f"{s['row_recall']*100:.1f}% | {s['event_recall']*100:.1f}% | "
            f"{s['macro_evt_recall']*100:.1f}% | {s['fp_per_user_month']:.2f} |"
        )

    lines.extend(
        [
            "",
            "## 2. Equal-Budget Comparison at **1% Flag Rate** (Synthetic Only, Prevalence = {:.2f}%)".format(prevalence * 100),
            "",
            "| Method | Flag Rate | P@1% | Row Recall | Event Recall | Macro Event Recall | FP / User / Month |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
    )
    for name, s in eq_1pct:
        lines.append(
            f"| `{name}` | {s['flag_rate']*100:.2f}% | {s['precision_at_k']*100:.1f}% | "
            f"{s['row_recall']*100:.1f}% | {s['event_recall']*100:.1f}% | "
            f"{s['macro_evt_recall']*100:.1f}% | {s['fp_per_user_month']:.2f} |"
        )

    lines.extend(
        [
            "",
            "## 3. Event-Level Recall by Anomaly Type with Wilson 95% CIs (Native Union Thresholds)",
            "",
            "| Anomaly Type | Seen in Train? | Events | Z-Score | Isolation Forest | Duplicate Rule | Velocity Burst | Frugal Union | Full Union |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
    )
    for atype in ALL_ANOMALY_TYPES:
        seen_str = "Yes" if atype in _TRAIN_ANOMALY_TYPES else "No (Unseen)"
        n_evts = tuned_union_res[0][1]["per_type_evt"][atype][4]
        cells = []
        for _, s in tuned_union_res:
            val, lo, hi, _, _ = s["per_type_evt"][atype]
            cells.append(f"{val*100:.1f}% ({lo*100:.0f}–{hi*100:.0f}%)")
        lines.append(f"| `{atype}` | {seen_str} | {n_evts} | {' | '.join(cells)} |")

    lines.extend(
        [
            "",
            "## 4. Ten Held-Out Explanation Examples (True Positives & False Positives)",
            "",
            *examples,
            "",
            f"## 5. General Benchmark (`ml/data/raw/creditcard/creditcard.csv`, Time-Split 70/30, Prevalence = {cc_prev*100:.3f}%)",
            "",
            "| Model | PR-AUC | Recall @ 50% Precision | Recall @ 80% Precision | Notes |",
            "| :--- | :---: | :---: | :---: | :--- |",
        ]
    )
    for r in cc_rows:
        lines.append(
            f"| `{r['model']}` | {r['pr_auc']} | {r['rec_50']} | {r['rec_80']} | {r['notes']} |"
        )

    _REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nWrote {_REPORT_PATH}")


if __name__ == "__main__":
    main()
