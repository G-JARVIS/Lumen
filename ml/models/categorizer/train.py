"""Config-driven training and evaluation script for Phase 5 Categorizer (Model A + Baselines)."""

from __future__ import annotations

import argparse
import platform
import time
from pathlib import Path
from typing import Any

import mlflow
import numpy as np
import pandas as pd
import yaml
from ml.models.categorizer.baselines import KeywordOnlyCategorizer, MajorityClassCategorizer
from ml.models.categorizer.evaluation import (
    compute_ece,
    confidence_band_shares,
    evaluate_predictions,
    measure_latency_ms,
    per_class_report_markdown,
    save_confusion_matrix_plot,
    save_reliability_curve_plot,
)
from ml.models.categorizer.interface import Categorizer
from ml.models.categorizer.rules import RulesCategorizer
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.output_guard import OutputGuard, add_output_args, ensure_utf8_stdout


def _load_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _normalize_for_overlap(text: str) -> str:
    return " ".join(text.lower().strip().split())


def run_sanity_checks(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    test_df: pd.DataFrame,
    text_col: str,
    label_col: str,
) -> None:
    """Print class distribution and assert zero train/test normalized text overlap."""
    print("\n=== SANITY CHECKS ===")
    for name, df in [("train", train_df), ("val", val_df), ("test", test_df)]:
        dist = df[label_col].value_counts().to_dict()
        print(f"{name} ({len(df)} rows) class distribution: {dist}")

    train_texts = {_normalize_for_overlap(t) for t in train_df[text_col].astype(str)}
    test_norm = test_df[text_col].astype(str).map(_normalize_for_overlap)
    overlap = train_texts.intersection(set(test_norm))
    if overlap:
        print(
            f"WARNING: Found {len(overlap)} overlapping normalized texts between train and test; dropping from test."
        )
        test_df.drop(test_df[test_norm.isin(overlap)].index, inplace=True)
        test_df.reset_index(drop=True, inplace=True)
        test_norm = test_df[text_col].astype(str).map(_normalize_for_overlap)
        overlap = train_texts.intersection(set(test_norm))
    assert (
        len(overlap) == 0
    ), f"Found {len(overlap)} overlapping normalized texts between train and test!"
    print("OK: 0 normalized text overlaps between train and test.\n")


def _compute_sample_weights(df: pd.DataFrame, cfg: dict[str, Any], weight: float) -> np.ndarray:
    india_col = cfg["data"]["india_like_col"]
    source_col = cfg["data"]["source_col"]
    sim_val = cfg["data"]["simulator_source_value"]
    mask = df[india_col].astype(bool) | (df[source_col].astype(str) == sim_val)
    return np.where(mask, weight, 1.0)


def _cap_others(df: pd.DataFrame, label_col: str, max_ratio: float, seed: int = 42) -> pd.DataFrame:
    """Downsample 'Others' so it is at most max_ratio of the resulting DataFrame."""
    others = df[df[label_col] == "Others"]
    non_others = df[df[label_col] != "Others"]
    max_others = int((max_ratio / (1.0 - max_ratio)) * len(non_others))
    if len(others) > max_others:
        others = others.sample(n=max_others, random_state=seed)
    return (
        pd.concat([non_others, others], ignore_index=True)
        .sample(frac=1.0, random_state=seed)
        .reset_index(drop=True)
    )


def _eval_row(
    name: str,
    mix: str,
    model: Categorizer,
    test_df: pd.DataFrame,
    heldout_df: pd.DataFrame,
    cfg: dict[str, Any],
    rules_cov_pct: float,
    ece_str_before: str,
    ece_str_after: str,
    size_mb: float | None,
    train_time_s: float | None,
    hardware: str,
    notes: str = "",
) -> dict[str, Any]:
    text_col = cfg["data"]["text_col"]
    label_col = cfg["data"]["label_col"]
    india_col = cfg["data"]["india_like_col"]
    source_col = cfg["data"]["source_col"]
    sim_val = cfg["data"]["simulator_source_value"]

    texts = test_df[text_col].astype(str).tolist()
    y_true = test_df[label_col].astype(str).tolist()
    preds = model.predict(texts)
    y_pred = [p[0] for p in preds]
    confs = [p[1] for p in preds]

    full_m = evaluate_predictions(y_true, y_pred, compute_ci=True)

    india_mask = test_df[india_col].astype(bool).to_numpy()
    sim_mask = (test_df[source_col].astype(str) == sim_val).to_numpy()

    india_m = evaluate_predictions(
        [y_true[i] for i in range(len(y_true)) if india_mask[i]],
        [y_pred[i] for i in range(len(y_pred)) if india_mask[i]],
    )
    sim_m = evaluate_predictions(
        [y_true[i] for i in range(len(y_true)) if sim_mask[i]],
        [y_pred[i] for i in range(len(y_pred)) if sim_mask[i]],
    )

    ho_texts = heldout_df[text_col].astype(str).tolist()
    ho_true = heldout_df[label_col].astype(str).tolist()
    ho_pred = [p[0] for p in model.predict(ho_texts)]
    ho_m = evaluate_predictions(ho_true, ho_pred)

    bands = confidence_band_shares(confs)
    latency_ms = measure_latency_ms(model, texts)

    return {
        "model": name,
        "mix": mix,
        "full_f1_ci": f"{full_m.macro_f1:.4f} ({full_m.ci_low:.3f}-{full_m.ci_high:.3f})",
        "weighted_f1": f"{full_m.weighted_f1:.4f}",
        "full_acc": f"{full_m.accuracy:.4f}",
        "no_others_f1": f"{full_m.macro_f1_no_others:.4f}",
        "no_others_acc": f"{full_m.acc_no_others:.4f}",
        "india_f1": f"{india_m.macro_f1:.4f}",
        "sim_f1": f"{sim_m.macro_f1:.4f}",
        "heldout_f1": f"{ho_m.macro_f1:.4f}",
        "rules_cov": f"{rules_cov_pct:.1f}%",
        "bands": f"{bands['auto_apply']:.1f}% / {bands['review']:.1f}% / {bands['suggest_only']:.1f}%",
        "ece_before": ece_str_before,
        "ece_after": ece_str_after,
        "latency_ms": f"{latency_ms:.3f}",
        "size_mb": f"{size_mb:.2f}" if size_mb is not None else "—",
        "train_time_s": f"{train_time_s:.2f}" if train_time_s is not None else "—",
        "hardware": hardware,
        "notes": notes,
        "_raw": {
            "full_f1": full_m.macro_f1,
            "india_f1": india_m.macro_f1,
            "sim_f1": sim_m.macro_f1,
            "heldout_f1": ho_m.macro_f1,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and evaluate Model A + baselines.")
    parser.add_argument("--config", type=Path, default=Path("ml/models/categorizer/config.yaml"))
    add_output_args(parser)
    args = parser.parse_args()
    ensure_utf8_stdout()
    guard = OutputGuard.from_args("categorizer_train", args)

    cfg = _load_config(args.config)
    train_df = pd.read_parquet(cfg["data"]["train_path"])
    val_df = pd.read_parquet(cfg["data"]["val_path"])
    test_df = pd.read_parquet(cfg["data"]["test_path"])
    heldout_df = pd.read_parquet(cfg["data"]["heldout_path"])

    text_col = cfg["data"]["text_col"]
    label_col = cfg["data"]["label_col"]

    run_sanity_checks(train_df, val_df, test_df, text_col, label_col)

    train_texts = train_df[text_col].astype(str).tolist()
    train_labels = train_df[label_col].astype(str).tolist()
    val_texts = val_df[text_col].astype(str).tolist()
    val_labels = val_df[label_col].astype(str).tolist()
    test_texts = test_df[text_col].astype(str).tolist()
    test_labels = test_df[label_col].astype(str).tolist()

    capped_df = _cap_others(
        train_df, label_col, cfg["training"]["others_cap_ratio"], cfg["training"]["random_state"]
    )
    capped_texts = capped_df[text_col].astype(str).tolist()
    capped_labels = capped_df[label_col].astype(str).tolist()

    hardware = f"CPU ({platform.processor() or platform.machine()})"
    rules_only = RulesCategorizer()
    rules_cov_pct = rules_only.coverage(test_texts) * 100.0

    rows: list[dict[str, Any]] = []

    # 1. Baselines
    rows.append(
        _eval_row(
            "Rules layer only",
            "—",
            rules_only,
            test_df,
            heldout_df,
            cfg,
            rules_cov_pct,
            "—",
            "—",
            0.01,
            0.0,
            "CPU",
            "Deterministic merchant regexes; unmatched -> Others",
        )
    )

    maj = MajorityClassCategorizer().fit(train_labels)
    rows.append(
        _eval_row(
            "Majority-Class Baseline",
            "—",
            maj,
            test_df,
            heldout_df,
            cfg,
            0.0,
            "—",
            "—",
            0.01,
            0.01,
            "CPU",
            f"Always predicts '{maj.majority_label}'",
        )
    )

    kw = KeywordOnlyCategorizer().fit(train_labels)
    rows.append(
        _eval_row(
            "Keyword-Only Baseline",
            "—",
            kw,
            test_df,
            heldout_df,
            cfg,
            0.0,
            "—",
            "—",
            0.01,
            0.01,
            "CPU",
            "Dictionary keyword hits + majority fallback",
        )
    )

    # 2. Model A variants
    guard.setup_mlflow(cfg["mlflow"]["experiment_name"])

    model_dir = guard.scratch_dir(cfg["outputs"]["model_dir"])
    model_dir.mkdir(parents=True, exist_ok=True)

    best_val_f1 = -1.0
    best_model: TfidfCategorizer | None = None
    best_label = ""
    best_path = model_dir / "model_a_best.joblib"

    non_others_mask = np.array([y != "Others" for y in test_labels])
    sim_mask = (
        test_df[cfg["data"]["source_col"]].astype(str) == cfg["data"]["simulator_source_value"]
    ).to_numpy()

    variants = [
        ("A: TF-IDF + LR", "lr", "Unweighted", train_texts, train_labels, None, None),
        (
            "A: TF-IDF + LR",
            "lr",
            "Weighted (2x)",
            train_texts,
            train_labels,
            _compute_sample_weights(train_df, cfg, cfg["training"]["india_simulator_weight"]),
            None,
        ),
        ("A: TF-IDF + LR", "lr", "Others-Capped (<=25%)", capped_texts, capped_labels, None, None),
        (
            "A: TF-IDF + LR",
            "lr",
            "class_weight=balanced",
            train_texts,
            train_labels,
            None,
            "balanced",
        ),
        ("A: TF-IDF + LinearSVC", "svc", "Unweighted", train_texts, train_labels, None, None),
        (
            "A: TF-IDF + LinearSVC",
            "svc",
            "Weighted (2x)",
            train_texts,
            train_labels,
            _compute_sample_weights(train_df, cfg, cfg["training"]["india_simulator_weight"]),
            None,
        ),
        (
            "A: TF-IDF + LinearSVC",
            "svc",
            "Others-Capped (<=25%)",
            capped_texts,
            capped_labels,
            None,
            None,
        ),
        (
            "A: TF-IDF + LinearSVC",
            "svc",
            "class_weight=balanced",
            train_texts,
            train_labels,
            None,
            "balanced",
        ),
    ]

    for name, clf_type, mix_label, tr_x, tr_y, weights, cw in variants:
        with mlflow.start_run(run_name=f"{name} [{mix_label}]"):
            t0 = time.perf_counter()
            model = TfidfCategorizer(
                classifier_type=clf_type,  # type: ignore[arg-type]
                char_ngram_range=tuple(cfg["model_a"]["char_ngram_range"]),
                word_ngram_range=tuple(cfg["model_a"]["word_ngram_range"]),
                max_features_char=cfg["model_a"]["max_features_char"],
                max_features_word=cfg["model_a"]["max_features_word"],
                c_value=cfg["model_a"]["c_value"],
                class_weight=cw,
                calibration_method=cfg["model_a"]["calibration_method"],
                use_rules=cfg["model_a"]["use_rules"],
                random_state=cfg["training"]["random_state"],
            )
            model.fit(tr_x, tr_y, val_texts=val_texts, val_labels=val_labels, sample_weight=weights)
            train_time_s = time.perf_counter() - t0

            val_preds = [p[0] for p in model.predict(val_texts)]
            val_m = evaluate_predictions(val_labels, val_preds)

            probs_b = model.predict_proba_raw(test_texts)
            probs_a = model.predict_proba_calibrated(test_texts)
            classes = model.classes_
            assert classes is not None

            ece_b_all = compute_ece(test_labels, probs_b, classes)
            ece_b_no = compute_ece(
                [test_labels[i] for i in range(len(test_labels)) if non_others_mask[i]],
                probs_b[non_others_mask],
                classes,
            )
            ece_b_sim = compute_ece(
                [test_labels[i] for i in range(len(test_labels)) if sim_mask[i]],
                probs_b[sim_mask],
                classes,
            )

            ece_a_all = compute_ece(test_labels, probs_a, classes)
            ece_a_no = compute_ece(
                [test_labels[i] for i in range(len(test_labels)) if non_others_mask[i]],
                probs_a[non_others_mask],
                classes,
            )
            ece_a_sim = compute_ece(
                [test_labels[i] for i in range(len(test_labels)) if sim_mask[i]],
                probs_a[sim_mask],
                classes,
            )

            ece_str_b = f"{ece_b_all:.4f} / {ece_b_no:.4f} / {ece_b_sim:.4f}"
            ece_str_a = f"{ece_a_all:.4f} / {ece_a_no:.4f} / {ece_a_sim:.4f}"

            slug = (
                mix_label.lower()
                .replace(" ", "_")
                .replace("(", "")
                .replace(")", "")
                .replace("<=", "le")
                .replace("=", "_")
            )
            artifact_path = model_dir / f"model_a_{clf_type}_{slug}.joblib"
            model.save(artifact_path)
            size_mb = artifact_path.stat().st_size / (1024 * 1024)

            row = _eval_row(
                name,
                mix_label,
                model,
                test_df,
                heldout_df,
                cfg,
                rules_cov_pct,
                ece_str_b,
                ece_str_a,
                size_mb,
                train_time_s,
                hardware,
                f"Val Macro-F1={val_m.macro_f1:.4f}",
            )
            rows.append(row)

            mlflow.log_params({"clf_type": clf_type, "mix": mix_label, "class_weight": str(cw)})
            mlflow.log_metrics(
                {
                    "val_macro_f1": val_m.macro_f1,
                    "test_macro_f1": row["_raw"]["full_f1"],
                    "india_macro_f1": row["_raw"]["india_f1"],
                    "sim_macro_f1": row["_raw"]["sim_f1"],
                    "heldout_macro_f1": row["_raw"]["heldout_f1"],
                    "ece_after_all": ece_a_all,
                    "train_time_s": train_time_s,
                }
            )

            if val_m.macro_f1 > best_val_f1:
                best_val_f1 = val_m.macro_f1
                best_model = model
                best_label = f"{name} [{mix_label}]"
                model.save(best_path)

    # 3. Diagnostic plots & per-class report for best Model A
    assert best_model is not None
    figures_dir = Path(cfg["outputs"]["figures_dir"])
    best_preds = [p[0] for p in best_model.predict(test_texts)]
    all_labels = sorted(set(test_labels))

    cm_path = figures_dir / "confusion_matrix_model_a.png"
    save_confusion_matrix_plot(
        test_labels, best_preds, all_labels, cm_path, title=f"Confusion Matrix — {best_label}"
    )

    probs_b = best_model.predict_proba_raw(test_texts)
    probs_a = best_model.predict_proba_calibrated(test_texts)
    ece_b = compute_ece(test_labels, probs_b, best_model.classes_)  # type: ignore[arg-type]
    ece_a = compute_ece(test_labels, probs_a, best_model.classes_)  # type: ignore[arg-type]
    rel_path = figures_dir / "reliability_curve_model_a.png"
    save_reliability_curve_plot(test_labels, probs_b, probs_a, best_model.classes_, ece_b, ece_a, rel_path)  # type: ignore[arg-type]

    per_class_md = per_class_report_markdown(test_labels, best_preds, all_labels)

    table_lines = [
        "# Categorizer Model Comparison (On This Dataset — Rebalanced)",
        "",
        "> **Note**: All metrics below are measured **on this dataset**. ECE columns report `Overall / non-Others / Simulator`.",
        "",
        "| Model | Mix | Full Test Macro-F1 (95% CI) | Weighted-F1 | Full Acc | Macro-F1 (no Others) | Acc (no Others) | `india_like` Macro-F1 | `simulator` Macro-F1 | Merchant-Heldout Macro-F1 | Rules Cov (%) | Conf Bands (Auto / Review / Suggest) | ECE Before (All / No-Oth / Sim) | ECE After (All / No-Oth / Sim) | Latency (ms/pred) | Size (MB) | Train Time (s) | Hardware | Notes |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |",
    ]
    for r in rows:
        table_lines.append(
            f"| {r['model']} | {r['mix']} | {r['full_f1_ci']} | {r['weighted_f1']} | {r['full_acc']} | "
            f"{r['no_others_f1']} | {r['no_others_acc']} | {r['india_f1']} | {r['sim_f1']} | {r['heldout_f1']} | "
            f"{r['rules_cov']} | {r['bands']} | {r['ece_before']} | {r['ece_after']} | {r['latency_ms']} | "
            f"{r['size_mb']} | {r['train_time_s']} | {r['hardware']} | {r['notes']} |"
        )

    for placeholder in [
        "| B: MiniLM-L6-v2 + LR | Unweighted | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | CPU | Pending confirmation |",
        "| C: Fine-Tuned Transformer | CPU Subset | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | CPU | Pending confirmation |",
    ]:
        table_lines.append(placeholder)

    table_lines.extend(
        [
            "",
            f"## Best Model A (by Val Macro-F1): `{best_label}`",
            "",
            "### Per-Class Precision / Recall / F1 (Full Test Set)",
            "",
            per_class_md,
            "",
            "### Diagnostic Plots",
            "",
            f"- Confusion Matrix: [confusion_matrix_model_a.png](file:///{cm_path.resolve().as_posix()})",
            f"- Reliability Curve: [reliability_curve_model_a.png](file:///{rel_path.resolve().as_posix()})",
            "",
        ]
    )

    guard.log_params(config=str(args.config), best_variant=best_label)
    guard.log_data(
        args.config,
        cfg["data"]["train_path"],
        cfg["data"]["val_path"],
        cfg["data"]["test_path"],
        cfg["data"]["heldout_path"],
    )
    guard.log_metrics({"best_val_macro_f1": best_val_f1})
    report_path = guard.path(cfg["outputs"]["report_path"])
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(table_lines), encoding="utf-8")
    print(f"Saved comparison report to {report_path}")
    guard.finalize()


if __name__ == "__main__":
    main()
