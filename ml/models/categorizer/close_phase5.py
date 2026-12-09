"""Close Phase 5: harmonised Model A vs B, confidence informativeness, review policy, paired bootstrap, and MLflow v2."""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Any

import mlflow
import numpy as np
import pandas as pd
import yaml
from ml.features.text import normalize_text
from ml.models.categorizer.embedding_model import EmbeddingCategorizer
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.output_guard import standard_guard
from sklearn.metrics import average_precision_score, confusion_matrix, f1_score, roc_auc_score


def _pair_confusion(y_true: list[str], y_pred: list[str], c1: str, c2: str) -> tuple[int, int]:
    """Return (c1->c2 count, c2->c1 count)."""
    cm = confusion_matrix(y_true, y_pred, labels=[c1, c2])
    return int(cm[0, 1]), int(cm[1, 0])


def _paired_merchant_bootstrap(
    y_true: list[str],
    pred_a: list[str],
    pred_b: list[str],
    merchants: list[str],
    n_boot: int = 500,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Paired bootstrap over merchants for Macro-F1(A) - Macro-F1(B)."""
    rng = np.random.default_rng(seed)
    m_to_idx: dict[str, list[int]] = {}
    for i, m in enumerate(merchants):
        m_to_idx.setdefault(m, []).append(i)
    keys = list(m_to_idx.keys())
    yt, pa, pb = np.asarray(y_true), np.asarray(pred_a), np.asarray(pred_b)

    obs = float(
        f1_score(yt, pa, average="macro", zero_division=0)
        - f1_score(yt, pb, average="macro", zero_division=0)
    )
    diffs = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        sampled = rng.choice(keys, size=len(keys), replace=True)
        idx = [i for k in sampled for i in m_to_idx[k]]
        fa = f1_score(yt[idx], pa[idx], average="macro", zero_division=0)
        fb = f1_score(yt[idx], pb[idx], average="macro", zero_division=0)
        diffs[b] = fa - fb
    return obs, float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))


def _evaluate_policy(
    y_true: list[str],
    y_pred_a: list[str],
    confs_a: np.ndarray,
    margins_a: np.ndarray,
    y_pred_b: list[str],
    is_ambig: np.ndarray,
    policy: dict[str, Any],
) -> dict[str, Any]:
    c_min = float(policy["auto_confidence_min"])
    m_min = float(policy["auto_margin_min"])
    s_floor = float(policy["suggest_floor"])
    req_ab = bool(policy["require_ab_agreement"])
    blk_amb = bool(policy["block_ambiguous_auto"])

    yt = np.asarray(y_true)
    pa = np.asarray(y_pred_a)
    pb = np.asarray(y_pred_b)

    auto_mask = (confs_a >= c_min) & (margins_a >= m_min)
    if req_ab:
        auto_mask = auto_mask & (pa == pb)
    if blk_amb:
        auto_mask = auto_mask & (~is_ambig)

    suggest_mask = (~auto_mask) & (confs_a < s_floor)
    review_mask = (~auto_mask) & (~suggest_mask)

    out: dict[str, Any] = {}
    n = max(len(yt), 1)
    for name, m in [("auto", auto_mask), ("review", review_mask), ("suggest", suggest_mask)]:
        cnt = int(np.sum(m))
        share = 100.0 * cnt / n
        prec = float(np.mean(yt[m] == pa[m])) if cnt > 0 else float("nan")
        out[name] = {"share": share, "prec": prec, "count": cnt}
    return out


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("categorizer_close_phase5", argv, __doc__ or "")
    mapping_cfg = yaml.safe_load(Path("ml/config/mapping.yaml").read_text(encoding="utf-8"))
    policy = yaml.safe_load(
        Path("ml/config/categorizer_thresholds.yaml").read_text(encoding="utf-8")
    )
    ambig_list: list[str] = mapping_cfg.get("ambiguous_merchants", [])
    ambig_re = re.compile(
        r"\b(" + "|".join(re.escape(a) for a in ambig_list) + r")\b", re.IGNORECASE
    )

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

    # Train Model A (harmonised)
    t0 = time.perf_counter()
    model_a = TfidfCategorizer(
        classifier_type="svc", calibration_method="isotonic", use_rules=True, random_state=42
    )
    model_a.fit(train_texts, train_labels, val_texts=val_texts, val_labels=val_labels)
    print(f"Trained harmonised Model A in {time.perf_counter() - t0:.2f}s")
    model_path = guard.path("ml/artifacts/categorizer/model_a_v2.joblib")
    model_a.save(model_path)

    # Train Model B (MiniLM-L6-v2 + LR) using cached unique normalized embeddings
    cache_dir = Path("ml/artifacts/categorizer/embeddings")
    model_b = EmbeddingCategorizer(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        max_seq_length=32,
        batch_size=128,
        classifier_type="lr",
        use_tfidf=False,
        use_rules=True,
        random_state=42,
    )
    tr_embs, _, _, _ = model_b.encode_cached(
        "train_harm", [normalize_text(t) for t in train_texts], cache_dir
    )
    val_embs, _, _, _ = model_b.encode_cached(
        "val_harm", [normalize_text(t) for t in val_texts], cache_dir
    )
    test_embs, _, _, _ = model_b.encode_cached(
        "test_harm", [normalize_text(t) for t in test_texts], cache_dir
    )
    ho_embs, _, _, _ = model_b.encode_cached(
        "ho_harm", [normalize_text(t) for t in ho_texts], cache_dir
    )
    model_b.fit(
        train_texts,
        train_labels,
        val_texts=val_texts,
        val_labels=val_labels,
        train_embs=tr_embs,
        val_embs=val_embs,
    )

    # Predictions & probabilities
    preds_a_test = model_a.predict(test_texts)
    y_pred_a = [p[0] for p in preds_a_test]
    probs_a = model_a.predict_proba_calibrated(test_texts)
    sorted_a = np.sort(probs_a, axis=1)
    confs_a = np.array([p[1] for p in preds_a_test])
    margins_a = sorted_a[:, -1] - sorted_a[:, -2]

    preds_b_test = model_b.predict(test_texts, embs=test_embs)
    y_pred_b = [p[0] for p in preds_b_test]
    is_ambig_test = np.array([bool(ambig_re.search(t)) for t in test_texts])

    # 2. BEFORE/AFTER CONFUSION PAIRS
    print("\n=== 2. HARMONISED CONFUSION PAIRS (Full Test) ===")
    for c1, c2 in [
        ("Food & Dining", "Groceries"),
        ("Travel", "Transport"),
        ("Entertainment", "Shopping"),
    ]:
        ab, ba = _pair_confusion(test_labels, y_pred_a, c1, c2)
        print(f"  {c1} <-> {c2}: {c1}->{c2}={ab}, {c2}->{c1}={ba}")

    # 3. CONFIDENCE INFORMATIVENESS (AUROC / AUPRC for error detection)
    print("\n=== 3. CONFIDENCE INFORMATIVENESS (Error Detection on Full Test) ===")
    is_err = (np.asarray(y_pred_a) != np.asarray(test_labels)).astype(int)
    signals = {
        "1 - confidence": 1.0 - confs_a,
        "1 - (top1 - top2 margin)": 1.0 - margins_a,
        "A vs B disagreement": (np.asarray(y_pred_a) != np.asarray(y_pred_b)).astype(float),
        "ambiguous_merchant": is_ambig_test.astype(float),
        "combined (1-conf + disag + ambig)": (1.0 - confs_a)
        + 0.5 * (np.asarray(y_pred_a) != np.asarray(y_pred_b))
        + 0.5 * is_ambig_test,
    }
    for sname, score in signals.items():
        auroc = roc_auc_score(is_err, score)
        auprc = average_precision_score(is_err, score)
        print(f"  {sname:35s} | AUROC={auroc:.4f} | AUPRC={auprc:.4f}")

    # Selective classification curve (accuracy vs coverage by margin)
    order = np.argsort(-margins_a)
    print("\nSelective Classification (sorted by margin):")
    for cov_pct in (100, 95, 90, 85, 80):
        k = int(len(order) * cov_pct / 100.0)
        sel = order[:k]
        acc = float(np.mean(np.asarray(y_pred_a)[sel] == np.asarray(test_labels)[sel]))
        print(f"  Coverage={cov_pct:3d}% -> Accuracy={acc:.4f}")

    # 4. REVIEW POLICY EVALUATION
    print("\n=== 4. REVIEW POLICY (categorizer_thresholds.yaml) ===")
    india_mask = test_df["is_india_like"].astype(bool).to_numpy()
    sim_mask = (test_df["source_dataset"].astype(str) == "lumen_simulator").to_numpy()

    for sname, mask in [
        ("Full Test", np.ones(len(test_labels), dtype=bool)),
        ("india_like", india_mask),
        ("simulator", sim_mask),
    ]:
        res = _evaluate_policy(
            [test_labels[i] for i in np.where(mask)[0]],
            [y_pred_a[i] for i in np.where(mask)[0]],
            confs_a[mask],
            margins_a[mask],
            [y_pred_b[i] for i in np.where(mask)[0]],
            is_ambig_test[mask],
            policy,
        )
        print(
            f"  [{sname:10s}] Auto: {res['auto']['share']:5.1f}% (prec={res['auto']['prec']:.4f}) | "
            f"Review: {res['review']['share']:5.1f}% (prec={res['review']['prec']:.4f}) | "
            f"Suggest: {res['suggest']['share']:5.1f}% (prec={res['suggest']['prec']:.4f})"
        )

    # 5. PAIRED BOOTSTRAP OVER MERCHANTS (A - B on merchant_heldout)
    print("\n=== 5. MERCHANT-HELDOUT & PAIRED BOOTSTRAP (A - B) ===")
    ho_pred_a = [p[0] for p in model_a.predict(ho_texts)]
    ho_pred_b = [p[0] for p in model_b.predict(ho_texts, embs=ho_embs)]
    ho_merchants = heldout_df["merchant_norm"].astype(str).tolist()
    f1_a_ho = f1_score(ho_labels, ho_pred_a, average="macro", zero_division=0)
    f1_b_ho = f1_score(ho_labels, ho_pred_b, average="macro", zero_division=0)
    diff, lo, hi = _paired_merchant_bootstrap(ho_labels, ho_pred_a, ho_pred_b, ho_merchants)
    print(f"  merchant_heldout (n={len(ho_labels)}, unique_merchants={len(set(ho_merchants))}):")
    print(f"    Model A Macro-F1={f1_a_ho:.4f} | Model B Macro-F1={f1_b_ho:.4f}")
    print(f"    Paired difference (A - B)={diff:+.4f}, 95% CI=({lo:+.4f}, {hi:+.4f})")
    print("  NOTE: Simulator-derived results are indicative only.")

    # 6. REGISTER VERSION 2 IN MLFLOW
    sha_text = Path("ml/data/frozen/final_test.sha256").read_text(encoding="utf-8").splitlines()[0]
    try:
        git_commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip()
    except Exception:
        git_commit = "unknown"

    guard.setup_mlflow("lumen-categorizer-phase5")
    with mlflow.start_run(run_name="Model-A-v2-Harmonised"):
        mlflow.log_params({"version": 2, "final_test_sha256": sha_text, "git_commit": git_commit})
        mlflow.log_metrics(
            {"heldout_f1_a": f1_a_ho, "heldout_f1_b": f1_b_ho, "paired_diff_ab": diff}
        )
        mlflow.log_artifact(str(model_path))
        mlflow.log_artifact("ml/config/mapping.yaml")
        mlflow.log_artifact("ml/config/categorizer_thresholds.yaml")
        mlflow.sklearn.log_model(
            model_a.calibrated_clf,
            name="calibrated_svc_v2",
            registered_model_name="lumen-categorizer-model-a",
            serialization_format="cloudpickle",
        )
    print("Registered lumen-categorizer-model-a version 2 in MLflow.")
    guard.finalize()


if __name__ == "__main__":
    main()
