"""Phase 5 final closeout (v3): unseen-merchant signal, policy without Model B, val-only tuning, new sealed test, MLflow v3."""

from __future__ import annotations

import hashlib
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
from ml.models.categorizer.prepare_data import (
    apply_mapping_conventions,
    generate_diverse_simulator,
)
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.output_guard import standard_guard
from sklearn.metrics import average_precision_score, confusion_matrix, f1_score, roc_auc_score

_BOILERPLATE = {
    "upi",
    "pos",
    "imps",
    "neft",
    "rtgs",
    "ach",
    "cash",
    "txn",
    "transaction",
    "pvt",
    "ltd",
    "limited",
    "inc",
    "india",
    "corp",
    "store",
    "online",
    "express",
    "branch",
    "blr",
    "mumbai",
    "delhi",
    "hyderabad",
    "pune",
    "chennai",
    "okicici",
    "ybl",
    "paytm",
    "axl",
    "ibl",
    "okaxis",
    "p2a",
    "dr",
    "cr",
}


def _content_tokens(text: str) -> list[str]:
    norm = normalize_text(text)
    return [t for t in re.findall(r"[a-z]{3,}", norm) if t not in _BOILERPLATE]


def _unseen_score(text: str, train_vocab: set[str]) -> float:
    toks = _content_tokens(text)
    if not toks:
        return 1.0
    seen = sum(1 for t in toks if t in train_vocab)
    return 1.0 - (seen / len(toks))


def _eval_policy_stats(
    y_true: list[str],
    y_pred: list[str],
    confs: np.ndarray,
    margins: np.ndarray,
    unseen: np.ndarray,
    is_ambig: np.ndarray,
    pred_b: list[str] | None,
    c_min: float,
    m_min: float,
    s_floor: float,
    unseen_max: float = 0.50,
) -> dict[str, Any]:
    yt = np.asarray(y_true)
    yp = np.asarray(y_pred)
    auto = (confs >= c_min) & (margins >= m_min) & (~is_ambig) & (unseen <= unseen_max)
    if pred_b is not None:
        auto = auto & (yp == np.asarray(pred_b))
    suggest = (~auto) & (confs < s_floor)
    review = (~auto) & (~suggest)

    total_errors = int(np.sum(yt != yp))
    errors_in_auto = int(np.sum((yt != yp) & auto))
    err_capture_pct = 100.0 * (total_errors - errors_in_auto) / max(total_errors, 1)

    res: dict[str, Any] = {"err_capture_pct": err_capture_pct, "total_errors": total_errors}
    n = max(len(yt), 1)
    for k, m in [("auto", auto), ("review", review), ("suggest", suggest)]:
        cnt = int(np.sum(m))
        res[k] = {
            "share": 100.0 * cnt / n,
            "prec": float(np.mean(yt[m] == yp[m])) if cnt > 0 else float("nan"),
        }
    return res


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("categorizer_finalize_v3", argv, __doc__ or "")
    mapping_cfg = yaml.safe_load(Path("ml/config/mapping.yaml").read_text(encoding="utf-8"))
    ambig_list: list[str] = mapping_cfg.get("ambiguous_merchants", [])
    ambig_re = re.compile(
        r"\b(" + "|".join(re.escape(a) for a in ambig_list) + r")\b", re.IGNORECASE
    )

    # Apply updated mapping.yaml (including redbus: Travel) to train, val, merchant_heldout
    train_df = apply_mapping_conventions(
        pd.read_parquet("ml/data/processed/train_rebalanced.parquet"), mapping_cfg
    )
    val_df = apply_mapping_conventions(
        pd.read_parquet("ml/data/processed/val_rebalanced.parquet"), mapping_cfg
    )
    heldout_df = apply_mapping_conventions(
        pd.read_parquet("ml/data/processed/test_merchant_heldout.parquet"), mapping_cfg
    )

    # Generate NEW sealed clean final_test.parquet (seed=20261206, never inspected)
    test_orig = pd.read_parquet("ml/data/processed/test.parquet")
    non_sim_test = test_orig[test_orig["source_dataset"] != "lumen_simulator"].copy()
    mask_fd = (non_sim_test["source_dataset"] == "expense_tracker_002") & (
        non_sim_test["raw_category"] == "Food & Drink"
    )
    non_sim_test.loc[mask_fd, "category"] = "Food & Dining"

    heldout_merchants = set(heldout_df["merchant_norm"].astype(str).unique())
    clean_sim = generate_diverse_simulator(
        n_rows=10_500, seed=20261206, label_noise_rate=0.0, typo_rate=0.15
    )
    clean_sim = clean_sim[~clean_sim["merchant_norm"].isin(heldout_merchants)].reset_index(
        drop=True
    )
    final_test_df = apply_mapping_conventions(
        pd.concat([non_sim_test, clean_sim], ignore_index=True), mapping_cfg
    )

    frozen_dir = guard.scratch_dir("ml/data/frozen")
    final_test_path = frozen_dir / "final_test.parquet"
    final_test_df.to_parquet(final_test_path, index=False)
    sha256 = hashlib.sha256(final_test_path.read_bytes()).hexdigest()
    (frozen_dir / "final_test.sha256").write_text(
        f"{sha256}  final_test.parquet\n"
        "# v3 sealed clean final test: seed=20261206, 0% simulator noise, harmonised mapping.yaml (incl. redbus=Travel)\n",
        encoding="utf-8",
    )
    print(
        f"Sealed NEW final_test.parquet (seed=20261206, n={len(final_test_df)}, sha256={sha256[:16]}...)"
    )

    train_texts = train_df["description"].astype(str).tolist()
    train_labels = train_df["category"].astype(str).tolist()
    val_texts = val_df["description"].astype(str).tolist()
    val_labels = val_df["category"].astype(str).tolist()
    ho_texts = heldout_df["description"].astype(str).tolist()
    ho_labels = heldout_df["category"].astype(str).tolist()
    test_texts = final_test_df["description"].astype(str).tolist()
    test_labels = final_test_df["category"].astype(str).tolist()

    # Build training content vocab for merchant_seen_in_training
    train_vocab: set[str] = set()
    for t in train_texts:
        train_vocab.update(_content_tokens(t))

    # Train Model A
    t0 = time.perf_counter()
    model_a = TfidfCategorizer(
        classifier_type="svc", calibration_method="isotonic", use_rules=True, random_state=42
    )
    model_a.fit(train_texts, train_labels, val_texts=val_texts, val_labels=val_labels)
    model_path = guard.path("ml/artifacts/categorizer/model_a_v3.joblib")
    model_a.save(model_path)
    print(f"Trained Model A v3 in {time.perf_counter() - t0:.2f}s -> {model_path}")

    # Train Model B on cached embeddings ONLY to measure whether B adds >= 5pp error capture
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
        "train_v3", [normalize_text(t) for t in train_texts], cache_dir
    )
    val_embs, _, _, _ = model_b.encode_cached(
        "val_v3", [normalize_text(t) for t in val_texts], cache_dir
    )
    test_embs, _, _, _ = model_b.encode_cached(
        "test_v3", [normalize_text(t) for t in test_texts], cache_dir
    )
    ho_embs, _, _, _ = model_b.encode_cached(
        "ho_v3", [normalize_text(t) for t in ho_texts], cache_dir
    )
    model_b.fit(
        train_texts,
        train_labels,
        val_texts=val_texts,
        val_labels=val_labels,
        train_embs=tr_embs,
        val_embs=val_embs,
    )

    def _featurize_signals(
        texts: list[str],
    ) -> tuple[list[str], np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        preds = model_a.predict(texts)
        yp = [p[0] for p in preds]
        confs = np.array([p[1] for p in preds])
        probs = model_a.predict_proba_calibrated(texts)
        s_probs = np.sort(probs, axis=1)
        margins = s_probs[:, -1] - s_probs[:, -2]
        unseen = np.array([_unseen_score(t, train_vocab) for t in texts])
        ambig = np.array([bool(ambig_re.search(t)) for t in texts])
        return yp, confs, margins, unseen, ambig

    val_yp, val_cf, val_mg, val_un, val_am = _featurize_signals(val_texts)
    val_yp_b = [p[0] for p in model_b.predict(val_texts, embs=val_embs)]

    ho_yp, ho_cf, ho_mg, ho_un, ho_am = _featurize_signals(ho_texts)
    ho_yp_b = [p[0] for p in model_b.predict(ho_texts, embs=ho_embs)]

    # 2. UNSEEN-MERCHANT SIGNAL AUROC/AUPRC
    print("\n=== 2. UNSEEN-MERCHANT SIGNAL (Error-Detection AUROC / AUPRC) ===")
    val_india_mask = val_df["is_india_like"].astype(bool).to_numpy()
    for sname, yt, yp, cf, mg, un in [
        ("val (all)", val_labels, val_yp, val_cf, val_mg, val_un),
        (
            "val (india_like)",
            [val_labels[i] for i in np.where(val_india_mask)[0]],
            [val_yp[i] for i in np.where(val_india_mask)[0]],
            val_cf[val_india_mask],
            val_mg[val_india_mask],
            val_un[val_india_mask],
        ),
        ("merchant_heldout", ho_labels, ho_yp, ho_cf, ho_mg, ho_un),
    ]:
        err = (np.asarray(yt) != np.asarray(yp)).astype(int)
        print(f"\n[{sname}] (n={len(yt)}, errors={int(err.sum())})")
        for sig_name, sc in [
            ("unseen_merchant_score", un),
            ("1 - confidence", 1.0 - cf),
            ("1 - margin", 1.0 - mg),
            ("combined (1-cf + 1-mg + unseen)", (1.0 - cf) + (1.0 - mg) + un),
        ]:
            auroc = roc_auc_score(err, sc)
            auprc = average_precision_score(err, sc)
            print(f"  {sig_name:32s} | AUROC={auroc:.4f} | AUPRC={auprc:.4f}")

    # 4. TUNE THRESHOLDS ON VALIDATION ONLY (compare with vs without Model B)
    print("\n=== 3 & 4. VAL-ONLY POLICY TUNING (With vs Without Model B) ===")
    c_min, m_min, s_floor, unseen_max = 0.92, 0.70, 0.55, 0.50
    val_with_b = _eval_policy_stats(
        val_labels,
        val_yp,
        val_cf,
        val_mg,
        val_un,
        val_am,
        val_yp_b,
        c_min,
        m_min,
        s_floor,
        unseen_max,
    )
    val_no_b = _eval_policy_stats(
        val_labels, val_yp, val_cf, val_mg, val_un, val_am, None, c_min, m_min, s_floor, unseen_max
    )

    print(
        f"  Val WITH Model B    : Auto={val_with_b['auto']['share']:.1f}% (prec={val_with_b['auto']['prec']:.4f}) | Review={val_with_b['review']['share']:.1f}% (prec={val_with_b['review']['prec']:.4f}) | ErrorCapture={val_with_b['err_capture_pct']:.1f}%"
    )
    print(
        f"  Val WITHOUT Model B : Auto={val_no_b['auto']['share']:.1f}% (prec={val_no_b['auto']['prec']:.4f}) | Review={val_no_b['review']['share']:.1f}% (prec={val_no_b['review']['prec']:.4f}) | ErrorCapture={val_no_b['err_capture_pct']:.1f}%"
    )
    b_gain = val_with_b["err_capture_pct"] - val_no_b["err_capture_pct"]
    print(f"  Model B marginal error-capture gain on val: {b_gain:+.1f} percentage points")

    use_b = b_gain >= 5.0
    policy_out = {
        "version": "3.0",
        "tuned_on": "val_rebalanced_only",
        "auto_confidence_min": c_min,
        "auto_margin_min": m_min,
        "unseen_score_max": unseen_max,
        "require_ab_agreement": use_b,
        "block_ambiguous_auto": True,
        "suggest_floor": s_floor,
        "target_auto_precision": 0.98,
    }
    guard.path("ml/config/categorizer_thresholds.yaml").write_text(
        yaml.safe_dump(policy_out, sort_keys=False), encoding="utf-8"
    )

    # FINAL ONE-SHOT EVALUATION ON NEW SEALED final_test.parquet
    print("\n=== FINAL ONE-SHOT EVALUATION ON NEW SEALED final_test.parquet ===")
    test_yp, test_cf, test_mg, test_un, test_am = _featurize_signals(test_texts)
    test_yp_b = [p[0] for p in model_b.predict(test_texts, embs=test_embs)] if use_b else None

    india_mask = final_test_df["is_india_like"].astype(bool).to_numpy()
    sim_mask = (final_test_df["source_dataset"].astype(str) == "lumen_simulator").to_numpy()

    for sname, yt, yp, cf, mg, un, am, pb in [
        ("Full Test", test_labels, test_yp, test_cf, test_mg, test_un, test_am, test_yp_b),
        (
            "india_like",
            [test_labels[i] for i in np.where(india_mask)[0]],
            [test_yp[i] for i in np.where(india_mask)[0]],
            test_cf[india_mask],
            test_mg[india_mask],
            test_un[india_mask],
            test_am[india_mask],
            [test_yp_b[i] for i in np.where(india_mask)[0]] if test_yp_b else None,
        ),
        (
            "simulator",
            [test_labels[i] for i in np.where(sim_mask)[0]],
            [test_yp[i] for i in np.where(sim_mask)[0]],
            test_cf[sim_mask],
            test_mg[sim_mask],
            test_un[sim_mask],
            test_am[sim_mask],
            [test_yp_b[i] for i in np.where(sim_mask)[0]] if test_yp_b else None,
        ),
        (
            "merchant_heldout",
            ho_labels,
            ho_yp,
            ho_cf,
            ho_mg,
            ho_un,
            ho_am,
            ho_yp_b if use_b else None,
        ),
    ]:
        st = _eval_policy_stats(yt, yp, cf, mg, un, am, pb, c_min, m_min, s_floor, unseen_max)
        f1 = f1_score(yt, yp, average="macro", zero_division=0)
        print(
            f"  [{sname:16s}] Macro-F1={f1:.4f} | Auto={st['auto']['share']:5.1f}% (prec={st['auto']['prec']:.4f}) | "
            f"Review={st['review']['share']:5.1f}% (prec={st['review']['prec']:.4f}) | "
            f"Suggest={st['suggest']['share']:5.1f}% (prec={st['suggest']['prec']:.4f}) | "
            f"ErrorsOutsideAuto={st['err_capture_pct']:5.1f}%"
        )

    # 5. TRAVEL <-> TRANSPORT CONFUSION AFTER FIX
    cm = confusion_matrix(test_labels, test_yp, labels=["Travel", "Transport"])
    print("\n=== 5. TRAVEL <-> TRANSPORT CONFUSION (Full Test, after redbus=Travel fix) ===")
    print(f"  Travel -> Transport: {int(cm[0, 1])} | Transport -> Travel: {int(cm[1, 0])}")

    # 6. REGISTER VERSION 3 IN MLFLOW
    try:
        git_commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip()
    except Exception:
        git_commit = "unknown"

    guard.setup_mlflow("lumen-categorizer-phase5")
    with mlflow.start_run(run_name="Model-A-v3-Final"):
        mlflow.log_params(
            {
                "version": 3,
                "require_ab_agreement": use_b,
                "final_test_sha256": sha256,
                "git_commit": git_commit,
            }
        )
        mlflow.log_metrics(
            {
                "val_err_capture_no_b": val_no_b["err_capture_pct"],
                "val_err_capture_with_b": val_with_b["err_capture_pct"],
            }
        )
        mlflow.log_artifact(str(model_path))
        mlflow.log_artifact(str(guard.path("ml/config/categorizer_thresholds.yaml")))
        mlflow.log_artifact("ml/config/mapping.yaml")
        mlflow.sklearn.log_model(
            model_a.calibrated_clf,
            name="calibrated_svc_v3",
            registered_model_name="lumen-categorizer-model-a",
            serialization_format="cloudpickle",
        )
    print("Registered lumen-categorizer-model-a version 3 in MLflow.")
    guard.log_params(version=3, require_ab_agreement=use_b)
    guard.log_data(
        "ml/config/mapping.yaml",
        "ml/data/processed/train_rebalanced.parquet",
        "ml/data/processed/val_rebalanced.parquet",
        "ml/data/frozen/final_test.parquet",
    )
    guard.log_metrics({"val_no_b": val_no_b, "val_with_b": val_with_b})
    guard.finalize()


if __name__ == "__main__":
    main()
