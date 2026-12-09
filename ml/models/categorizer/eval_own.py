"""Evaluate trained Model A on a user-supplied hand-labelled CSV (one-shot check)."""

from __future__ import annotations

import argparse
import difflib
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, classification_report, f1_score
import yaml

from ml.models.categorizer.tfidf_model import TfidfCategorizer


def _closest_label(bad: str, valid_labels: list[str]) -> str:
    matches = difflib.get_close_matches(bad, valid_labels, n=1, cutoff=0.0)
    if matches:
        return matches[0]
    # Substring fallback (e.g. "Food" -> "Food & Dining")
    for v in valid_labels:
        if bad.lower() in v.lower():
            return v
    return valid_labels[0]


def _bootstrap_ci(
    y_true: list[str],
    y_pred: list[str],
    n_boot: int = 500,
    seed: int = 42,
) -> tuple[tuple[float, float], tuple[float, float]]:
    rng = np.random.default_rng(seed)
    yt = np.asarray(y_true)
    yp = np.asarray(y_pred)
    n = len(yt)
    accs = np.empty(n_boot, dtype=float)
    f1s = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        idx = rng.integers(0, n, size=n)
        accs[b] = accuracy_score(yt[idx], yp[idx])
        f1s[b] = f1_score(yt[idx], yp[idx], average="macro", zero_division=0)
    return (
        (float(np.percentile(accs, 2.5)), float(np.percentile(accs, 97.5))),
        (float(np.percentile(f1s, 2.5)), float(np.percentile(f1s, 97.5))),
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate Model A on hand-labelled personal transactions."
    )
    parser.add_argument("--csv", type=Path, default=Path("ml/data/own_eval/my_transactions.csv"))
    parser.add_argument(
        "--model", type=Path, default=Path("ml/artifacts/categorizer/model_a_v2.joblib")
    )
    parser.add_argument(
        "--thresholds", type=Path, default=Path("ml/config/categorizer_thresholds.yaml")
    )
    parser.add_argument("--errors-out", type=Path, default=Path("ml/reports/own_eval_errors.csv"))
    args = parser.parse_args()

    df = pd.read_csv(args.csv)
    model = TfidfCategorizer.load(args.model)
    assert model.classes_ is not None
    valid_labels = [str(c) for c in model.classes_]
    valid_set = set(valid_labels)

    # 1. Validate my_label against model's label list
    raw_labels = df["my_label"].astype(str).str.strip().tolist()
    bad_labels = sorted({lbl for lbl in raw_labels if lbl not in valid_set})
    if bad_labels:
        print(
            "ERROR: Unknown labels found in my_label. Fix them before evaluating:", file=sys.stderr
        )
        for bad in bad_labels:
            suggestion = _closest_label(bad, valid_labels)
            print(f"  - {bad!r} -> closest valid label: {suggestion!r}", file=sys.stderr)
        print(f"\nValid labels ({len(valid_labels)}): {valid_labels}", file=sys.stderr)
        sys.exit(1)

    # 2. Warn loudly if fewer than 100 rows
    n_rows = len(df)
    if n_rows < 100:
        print(
            f"\n[WARNING] Only {n_rows} rows (< 100): results are statistically UNRELIABLE!\n",
            file=sys.stderr,
        )

    texts = df["raw_description"].astype(str).tolist()
    amounts = df["amount"].astype(int).tolist() if "amount" in df.columns else None
    preds = model.predict(texts, amounts=amounts)
    y_pred = [p[0] for p in preds]
    confs = np.array([p[1] for p in preds], dtype=float)

    # Overall metrics + 95% bootstrap CIs
    acc = float(accuracy_score(raw_labels, y_pred))
    macro_f1 = float(f1_score(raw_labels, y_pred, average="macro", zero_division=0))
    acc_ci, f1_ci = _bootstrap_ci(raw_labels, y_pred)

    print(f"=== OWN EVAL SUMMARY ({n_rows} rows from {args.csv}) ===")
    print(f"Accuracy : {acc:.4f} (95% CI: {acc_ci[0]:.4f} - {acc_ci[1]:.4f})")
    print(f"Macro-F1 : {macro_f1:.4f} (95% CI: {f1_ci[0]:.4f} - {f1_ci[1]:.4f})")

    # 3a. Per-class support with <5 unreliable flag
    print("\n=== PER-CLASS REPORT ===")
    report: dict[str, dict[str, float]] = classification_report(
        raw_labels, y_pred, labels=sorted(set(raw_labels)), output_dict=True, zero_division=0
    )
    for lbl in sorted(set(raw_labels)):
        row = report[lbl]
        sup = int(row["support"])
        flag = " [UNRELIABLE: support < 5]" if sup < 5 else ""
        print(
            f"  {lbl:18s} | P={row['precision']:.4f} R={row['recall']:.4f} "
            f"F1={row['f1-score']:.4f} | support={sup}{flag}"
        )

    # 3b. Ambiguous note split
    if "note" in df.columns:
        is_ambig = df["note"].astype(str).str.strip().str.lower() == "ambiguous"
        print("\n=== BY NOTE (ambiguous vs others) ===")
        for grp_name, mask in [("note=ambiguous", is_ambig), ("others", ~is_ambig)]:
            idx = np.where(mask.to_numpy())[0]
            if len(idx) == 0:
                print(f"  {grp_name:15s}: n=0")
            else:
                yt_g = [raw_labels[i] for i in idx]
                yp_g = [y_pred[i] for i in idx]
                print(
                    f"  {grp_name:15s}: n={len(idx):3d} | Acc={accuracy_score(yt_g, yp_g):.4f} | "
                    f"Macro-F1={f1_score(yt_g, yp_g, average='macro', zero_division=0):.4f}"
                )

    # 3c. Confidence bands
    policy = yaml.safe_load(args.thresholds.read_text(encoding="utf-8"))
    auto_min = float(policy["auto_confidence_min"])
    suggest_floor = float(policy["suggest_floor"])
    yt_arr = np.asarray(raw_labels)
    yp_arr = np.asarray(y_pred)

    print(
        f"\n=== CONFIDENCE BANDS (auto>={auto_min:.2f}, review=[{suggest_floor:.2f}, {auto_min:.2f}), suggest<{suggest_floor:.2f}) ==="
    )
    bands = [
        ("auto", confs >= auto_min),
        ("review", (confs >= suggest_floor) & (confs < auto_min)),
        ("suggest", confs < suggest_floor),
    ]
    for bname, mask in bands:
        cnt = int(np.sum(mask))
        share = 100.0 * cnt / max(n_rows, 1)
        b_acc = float(np.mean(yt_arr[mask] == yp_arr[mask])) if cnt > 0 else float("nan")
        print(f"  {bname:8s}: {cnt:4d} ({share:5.1f}%) | Acc={b_acc:.4f}")

    # 4. 20 most confident wrong predictions + CSV export
    err_df = df.copy()
    err_df["predicted_label"] = y_pred
    err_df["confidence"] = confs
    wrong_df = err_df[
        err_df["my_label"].astype(str).str.strip() != err_df["predicted_label"]
    ].sort_values("confidence", ascending=False)

    args.errors_out.parent.mkdir(parents=True, exist_ok=True)
    wrong_df.to_csv(args.errors_out, index=False)
    print(f"\nSaved {len(wrong_df)} wrong predictions to {args.errors_out}")

    print("\n=== TOP 20 MOST CONFIDENT WRONG PREDICTIONS ===")
    for _, r in wrong_df.head(20).iterrows():
        print(
            f"  RAW={r['raw_description']!r} | TRUE={r['my_label']} | "
            f"PRED={r['predicted_label']} ({r['confidence']:.4f})"
        )


if __name__ == "__main__":
    main()
