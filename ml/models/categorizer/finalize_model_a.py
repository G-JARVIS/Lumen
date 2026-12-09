"""Finalize Phase 5 for Model A (TF-IDF + LinearSVC, unweighted, isotonic-calibrated)."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import mlflow
import numpy as np
import pandas as pd
from ml.features.text import normalize_text
from ml.models.categorizer.evaluation import (
    compute_ece,
    save_reliability_curve_plot,
)
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.output_guard import standard_guard
from sklearn.metrics import classification_report, confusion_matrix, f1_score


def cluster_bootstrap_ci(
    y_true: list[str],
    y_pred: list[str],
    clusters: list[str],
    n_bootstrap: int = 300,
    seed: int = 42,
) -> tuple[float, float]:
    """95% CI for macro-F1 by resampling clusters (unique normalized texts or merchants)."""
    rng = np.random.default_rng(seed)
    cluster_to_idx: dict[str, list[int]] = {}
    for i, c in enumerate(clusters):
        cluster_to_idx.setdefault(c, []).append(i)
    keys = list(cluster_to_idx.keys())
    n_clusters = len(keys)
    yt = np.asarray(y_true)
    yp = np.asarray(y_pred)

    scores = np.empty(n_bootstrap, dtype=float)
    for b in range(n_bootstrap):
        sampled_keys = rng.choice(keys, size=n_clusters, replace=True)
        idx = [i for k in sampled_keys for i in cluster_to_idx[k]]
        scores[b] = f1_score(yt[idx], yp[idx], average="macro", zero_division=0)
    return float(np.percentile(scores, 2.5)), float(np.percentile(scores, 97.5))


def risk_coverage_table(
    y_true: list[str],
    y_pred: list[str],
    confs: list[float],
    thresholds: tuple[float, ...] = (0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95, 0.98),
) -> list[dict[str, float]]:
    yt = np.asarray(y_true)
    yp = np.asarray(y_pred)
    cf = np.asarray(confs)
    n = max(len(yt), 1)
    rows = []
    for thr in thresholds:
        mask = cf >= thr
        cov = 100.0 * float(np.sum(mask)) / n
        if np.any(mask):
            prec = float(np.mean(yt[mask] == yp[mask]))
            no_mask = mask & (yt != "Others")
            prec_no = float(np.mean(yt[no_mask] == yp[no_mask])) if np.any(no_mask) else 0.0
        else:
            prec = 0.0
            prec_no = 0.0
        rows.append({"thr": thr, "cov": cov, "prec": prec, "prec_no": prec_no})
    return rows


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("categorizer_finalize_model_a", argv, __doc__ or "")
    train_df = pd.read_parquet("ml/data/processed/train_rebalanced.parquet")
    val_df = pd.read_parquet("ml/data/processed/val_rebalanced.parquet")
    test_df = pd.read_parquet("ml/data/frozen/final_test.parquet")
    heldout_df = pd.read_parquet("ml/data/processed/test_merchant_heldout.parquet")

    train_texts = train_df["description"].astype(str).tolist()
    train_labels = train_df["category"].astype(str).tolist()
    val_texts = val_df["description"].astype(str).tolist()
    val_labels = val_df["category"].astype(str).tolist()
    test_texts = test_df["description"].astype(str).tolist()
    test_labels = test_df["category"].astype(str).tolist()
    ho_texts = heldout_df["description"].astype(str).tolist()
    ho_labels = heldout_df["category"].astype(str).tolist()

    # Train Model A (TF-IDF + LinearSVC, unweighted, isotonic-calibrated)
    t0 = time.perf_counter()
    model_a = TfidfCategorizer(
        classifier_type="svc", calibration_method="isotonic", use_rules=True, random_state=42
    )
    model_a.fit(train_texts, train_labels, val_texts=val_texts, val_labels=val_labels)
    train_s = time.perf_counter() - t0
    model_path = guard.path("ml/artifacts/categorizer/model_a_final.joblib")
    model_a.save(model_path)
    print(f"Trained Model A in {train_s:.2f}s -> {model_path}")

    # Predictions
    test_preds = model_a.predict(test_texts)
    test_y_pred = [p[0] for p in test_preds]
    test_confs = [p[1] for p in test_preds]

    ho_preds = model_a.predict(ho_texts)
    ho_y_pred = [p[0] for p in ho_preds]
    ho_confs = [p[1] for p in ho_preds]

    india_mask = test_df["is_india_like"].astype(bool).to_numpy()
    sim_mask = (test_df["source_dataset"].astype(str) == "lumen_simulator").to_numpy()

    india_y_true = [test_labels[i] for i in range(len(test_labels)) if india_mask[i]]
    india_y_pred = [test_y_pred[i] for i in range(len(test_y_pred)) if india_mask[i]]
    india_confs = [test_confs[i] for i in range(len(test_confs)) if india_mask[i]]

    sim_y_true = [test_labels[i] for i in range(len(test_labels)) if sim_mask[i]]
    sim_y_pred = [test_y_pred[i] for i in range(len(test_y_pred)) if sim_mask[i]]
    sim_confs = [test_confs[i] for i in range(len(test_confs)) if sim_mask[i]]

    # 1. RISK-COVERAGE & DERIVED THRESHOLDS
    print("\n=== 1. RISK-COVERAGE FOR MODEL A ===")
    rc_full = risk_coverage_table(test_labels, test_y_pred, test_confs)
    rc_india = risk_coverage_table(india_y_true, india_y_pred, india_confs)
    rc_sim = risk_coverage_table(sim_y_true, sim_y_pred, sim_confs)
    rc_ho = risk_coverage_table(ho_labels, ho_y_pred, ho_confs)

    for sname, rc in [
        ("Full Test", rc_full),
        ("india_like", rc_india),
        ("simulator", rc_sim),
        ("merchant_heldout", rc_ho),
    ]:
        print(f"\n[{sname}]")
        for r in rc:
            print(
                f"  thr={r['thr']:.2f} | cov={r['cov']:5.1f}% | prec={r['prec']:.4f} | prec_non_others={r['prec_no']:.4f}"
            )

    # Derive thresholds: auto-apply = lowest thr with prec >= 0.98 on BOTH india_like & full_test
    auto_thr = 0.98
    for r_f, r_i in zip(rc_full, rc_india):
        if r_f["prec"] >= 0.98 and r_i["prec"] >= 0.98:
            auto_thr = r_f["thr"]
            break
    review_thr = 0.98
    for r_f, r_i in zip(rc_full, rc_india):
        if 0.90 <= r_f["prec"] < 0.98 or 0.90 <= r_i["prec"] < 0.98:
            review_thr = min(review_thr, r_f["thr"])
    if review_thr >= auto_thr:
        review_thr = 0.60

    cf_arr = np.asarray(test_confs)
    auto_share = 100.0 * float(np.mean(cf_arr >= auto_thr))
    rev_share = 100.0 * float(np.mean((cf_arr >= review_thr) & (cf_arr < auto_thr)))
    sug_share = 100.0 * float(np.mean(cf_arr < review_thr))
    print(
        f"\nDerived thresholds: auto_apply >= {auto_thr:.2f}, review [{review_thr:.2f}, {auto_thr:.2f}), suggest < {review_thr:.2f}"
    )
    print(
        f"Resulting Full Test band shares: Auto={auto_share:.2f}% | Review={rev_share:.2f}% | Suggest={sug_share:.2f}%"
    )
    if rev_share < 5.0:
        print(
            f"NOTE: Review band ({rev_share:.2f}%) is under 5% because isotonic calibration + LinearSVC produces "
            "sharp probabilities clustered near 1.0 or <0.6. Fix: use sigmoid/temperature scaling (softer tails) "
            "or widen the review band (e.g. 0.50-0.95) for human-in-the-loop triage."
        )

    # 2. CLUSTER BOOTSTRAP CIs
    print("\n=== 2. CLUSTER BOOTSTRAP 95% CIs ===")
    test_clusters = [normalize_text(t) for t in test_texts]
    india_clusters = [test_clusters[i] for i in range(len(test_clusters)) if india_mask[i]]
    sim_clusters = [test_clusters[i] for i in range(len(test_clusters)) if sim_mask[i]]
    ho_clusters = heldout_df["merchant_norm"].astype(str).tolist()

    ci_full = cluster_bootstrap_ci(test_labels, test_y_pred, test_clusters)
    ci_india = cluster_bootstrap_ci(india_y_true, india_y_pred, india_clusters)
    ci_sim = cluster_bootstrap_ci(sim_y_true, sim_y_pred, sim_clusters)
    ci_ho = cluster_bootstrap_ci(ho_labels, ho_y_pred, ho_clusters)

    for sname, yt, yp, cl, ci in [
        ("Full Test", test_labels, test_y_pred, test_clusters, ci_full),
        ("india_like", india_y_true, india_y_pred, india_clusters, ci_india),
        ("simulator", sim_y_true, sim_y_pred, sim_clusters, ci_sim),
        ("merchant_heldout (by merchant)", ho_labels, ho_y_pred, ho_clusters, ci_ho),
    ]:
        f1 = f1_score(yt, yp, average="macro", zero_division=0)
        print(
            f"  {sname}: n={len(yt)}, unique_clusters={len(set(cl))}, Macro-F1={f1:.4f}, Cluster 95% CI=({ci[0]:.4f}-{ci[1]:.4f})"
        )

    # 3. PER-CLASS REPORT, TOP 10 CONFUSIONS, 20 VAL MISCLASSIFICATIONS
    print("\n=== 3. PER-CLASS REPORT (Full Test & india_like) ===")
    print("-- Full Test --")
    print(classification_report(test_labels, test_y_pred, digits=4, zero_division=0))
    print("-- india_like --")
    print(classification_report(india_y_true, india_y_pred, digits=4, zero_division=0))

    labels_sorted = sorted(set(test_labels))
    cm = confusion_matrix(test_labels, test_y_pred, labels=labels_sorted)
    conf_pairs: list[tuple[int, str, str]] = []
    for i, t_lbl in enumerate(labels_sorted):
        for j, p_lbl in enumerate(labels_sorted):
            if i != j and cm[i, j] > 0:
                conf_pairs.append((int(cm[i, j]), t_lbl, p_lbl))
    conf_pairs.sort(reverse=True)
    print("-- Top 10 Confused Class Pairs (Full Test) --")
    for cnt, t_lbl, p_lbl in conf_pairs[:10]:
        print(f"  {t_lbl} -> {p_lbl}: {cnt}")

    val_india = val_df[val_df["is_india_like"].astype(bool)].copy()
    val_preds = model_a.predict(val_india["description"].astype(str).tolist())
    val_india["pred"] = [p[0] for p in val_preds]
    val_india["conf"] = [p[1] for p in val_preds]
    val_mis = val_india[val_india["category"] != val_india["pred"]].head(20)
    print(
        f"\n-- 20 Validation Misclassifications from india_like (out of {len(val_india)} rows) --"
    )
    for _, r in val_mis.iterrows():
        raw = str(r["description"])
        print(
            f"  RAW: {raw!r} | NORM: {normalize_text(raw)!r} | TRUE: {r['category']} | PRED: {r['pred']} ({r['conf']:.3f})"
        )

    # 4. CALIBRATION UNDER SHIFT (india_like vs simulator)
    print("\n=== 4. CALIBRATION UNDER SHIFT (india_like) ===")
    india_texts = [test_texts[i] for i in range(len(test_texts)) if india_mask[i]]
    sim_texts = [test_texts[i] for i in range(len(test_texts)) if sim_mask[i]]
    classes = model_a.classes_
    assert classes is not None

    ece_india_raw = compute_ece(india_y_true, model_a.predict_proba_raw(india_texts), classes)
    ece_india_cal = compute_ece(
        india_y_true, model_a.predict_proba_calibrated(india_texts), classes
    )
    ece_sim_cal = compute_ece(sim_y_true, model_a.predict_proba_calibrated(sim_texts), classes)
    print(
        f"  india_like ECE: raw={ece_india_raw:.4f} -> val-calibrated={ece_india_cal:.4f} (vs simulator={ece_sim_cal:.4f})"
    )

    # Test calibrating on val mix with 5x upsampled india_like rows
    val_india_mask = val_df["is_india_like"].astype(bool).to_numpy()
    val_india_df = val_df[val_india_mask]
    val_shifted = pd.concat([val_df] + [val_india_df] * 4, ignore_index=True)
    model_shift = TfidfCategorizer(
        classifier_type="svc", calibration_method="isotonic", use_rules=True, random_state=42
    )
    model_shift.fit(
        train_texts,
        train_labels,
        val_texts=val_shifted["description"].astype(str).tolist(),
        val_labels=val_shifted["category"].astype(str).tolist(),
    )
    ece_india_shift = compute_ece(india_y_true, model_shift.predict_proba_calibrated(india_texts), model_shift.classes_)  # type: ignore[arg-type]
    print(f"  india_like ECE after 5x india_like calibration mix: {ece_india_shift:.4f}")

    rel_india_path = Path("ml/reports/figures/reliability_curve_india_like.png")
    save_reliability_curve_plot(
        india_y_true,
        model_a.predict_proba_raw(india_texts),
        model_a.predict_proba_calibrated(india_texts),
        classes,
        ece_india_raw,
        ece_india_cal,
        rel_india_path,
    )
    print(f"  Saved india_like reliability curve to {rel_india_path}")

    # 7. REGISTER IN MLFLOW WITH METADATA
    sha_text = Path("ml/data/frozen/final_test.sha256").read_text(encoding="utf-8").strip()
    try:
        git_commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip()
    except Exception:
        git_commit = "unknown"

    guard.setup_mlflow("lumen-categorizer-phase5")
    with mlflow.start_run(run_name="Model-A-Final-Registered"):
        mlflow.log_params(
            {
                "model_type": "TF-IDF + LinearSVC (unweighted, isotonic)",
                "auto_apply_threshold": auto_thr,
                "review_threshold": review_thr,
                "final_test_sha256": sha_text,
                "git_commit": git_commit,
                "n_labels": len(labels_sorted),
            }
        )
        mlflow.log_dict(
            {"labels": labels_sorted, "auto_thr": auto_thr, "review_thr": review_thr},
            "model_metadata.json",
        )
        mlflow.log_artifact(str(model_path))
        mlflow.sklearn.log_model(
            model_a.calibrated_clf,
            name="calibrated_svc",
            registered_model_name="lumen-categorizer-model-a",
            serialization_format="cloudpickle",
        )
    print(f"Registered lumen-categorizer-model-a in MLflow (git={git_commit})")
    guard.finalize()


if __name__ == "__main__":
    main()
