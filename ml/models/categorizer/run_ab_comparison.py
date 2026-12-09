"""Compare Model A (TF-IDF), Model B (MiniLM-L6-v2), and Model B+ (TF-IDF + MiniLM-L6-v2) on sealed final_test."""

from __future__ import annotations

import platform
import time
from pathlib import Path
from typing import Any

import mlflow
import numpy as np
import pandas as pd
import yaml
from ml.features.text import normalize_text
from ml.models.categorizer.embedding_model import EmbeddingCategorizer
from ml.models.categorizer.evaluation import confidence_band_shares, evaluate_predictions
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.output_guard import standard_guard


def _load_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _measure_token_lengths(texts: list[str], model_name: str) -> tuple[dict[str, float], int]:
    """Measure token-length distribution and choose max_seq_length (32 if <1% exceed 32, else 48 or 64)."""
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_name)
    unique_texts = list(set(texts))
    enc = tok(unique_texts, truncation=False, padding=False)
    lengths = np.array([len(ids) for ids in enc["input_ids"]], dtype=np.int32)

    pct_gt_32 = float(np.mean(lengths > 32) * 100.0)
    pct_gt_48 = float(np.mean(lengths > 48) * 100.0)
    stats = {
        "p50": float(np.percentile(lengths, 50)),
        "p95": float(np.percentile(lengths, 95)),
        "p99": float(np.percentile(lengths, 99)),
        "max": float(np.max(lengths)),
        "pct_gt_32": pct_gt_32,
        "pct_gt_48": pct_gt_48,
    }
    if pct_gt_32 < 1.0:
        chosen = 32
    elif pct_gt_48 < 1.0:
        chosen = 48
    else:
        chosen = 64
    return stats, chosen


def _risk_coverage_rows(
    y_true: list[str],
    y_pred: list[str],
    confs: list[float],
    thresholds: tuple[float, ...] = (0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95),
) -> list[dict[str, Any]]:
    yt = np.asarray(y_true)
    yp = np.asarray(y_pred)
    cf = np.asarray(confs)
    n = len(yt)
    out = []
    for thr in thresholds:
        mask = cf >= thr
        cov = 100.0 * float(np.sum(mask)) / max(n, 1)
        if np.any(mask):
            acc = float(np.mean(yt[mask] == yp[mask]))
            no_mask = mask & (yt != "Others")
            prec_no = float(np.mean(yt[no_mask] == yp[no_mask])) if np.any(no_mask) else 0.0
        else:
            acc = 0.0
            prec_no = 0.0
        out.append({"thr": thr, "cov": cov, "acc": acc, "prec_no": prec_no})
    return out


def _measure_batch_latency(model: Any, texts: list[str]) -> tuple[float, float]:
    t0 = time.perf_counter()
    for t in texts[:20]:
        model.predict([t])
    b1_ms = ((time.perf_counter() - t0) * 1000.0) / 20.0

    t1 = time.perf_counter()
    model.predict(texts[:64])
    b64_ms = ((time.perf_counter() - t1) * 1000.0) / 64.0
    return b1_ms, b64_ms


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("categorizer_ab_comparison", argv, __doc__ or "")
    t_pipeline = time.perf_counter()
    cfg = _load_config(Path("ml/models/categorizer/config.yaml"))

    t0 = time.perf_counter()
    train_df = pd.read_parquet("ml/data/processed/train_rebalanced.parquet")
    val_df = pd.read_parquet("ml/data/processed/val_rebalanced.parquet")
    test_df = pd.read_parquet("ml/data/frozen/final_test.parquet")
    heldout_df = pd.read_parquet("ml/data/processed/test_merchant_heldout.parquet")
    noisy_df = pd.read_parquet("ml/data/frozen/noisy_sim_test.parquet")
    print(f"[STAGE: Load data] {time.perf_counter() - t0:.2f}s")

    # Report Others share per source and per-class support
    print("\n=== OTHERS SHARE PER SOURCE (final_test) ===")
    for src, grp in test_df.groupby("source_dataset"):
        pct = 100.0 * (grp["category"] == "Others").mean()
        print(f"  {src}: {pct:.2f}% ({(grp['category'] == 'Others').sum()}/{len(grp)})")

    print("\n=== PER-CLASS SUPPORT ===")
    for sname, sdf in [
        ("final_test", test_df),
        ("merchant_heldout", heldout_df),
        ("noisy_sim_test", noisy_df),
    ]:
        print(f"  {sname} ({len(sdf)} rows): {sdf['category'].value_counts().to_dict()}")

    train_texts = train_df["description"].astype(str).tolist()
    train_labels = train_df["category"].astype(str).tolist()
    val_texts = val_df["description"].astype(str).tolist()
    val_labels = val_df["category"].astype(str).tolist()
    test_texts = test_df["description"].astype(str).tolist()
    test_labels = test_df["category"].astype(str).tolist()
    ho_texts = heldout_df["description"].astype(str).tolist()
    ho_labels = heldout_df["category"].astype(str).tolist()
    noisy_texts = noisy_df["description"].astype(str).tolist()
    noisy_labels = noisy_df["category"].astype(str).tolist()

    # Normalized texts for unique-text embedding encoding
    train_norm = [normalize_text(t) for t in train_texts]
    val_norm = [normalize_text(t) for t in val_texts]
    test_norm = [normalize_text(t) for t in test_texts]
    ho_norm = [normalize_text(t) for t in ho_texts]
    noisy_norm = [normalize_text(t) for t in noisy_texts]

    # 1. Token-length distribution
    t0 = time.perf_counter()
    model_name = cfg["model_b"]["model_name"]
    tok_stats, chosen_seq_len = _measure_token_lengths(
        train_norm + val_norm + test_norm, model_name
    )
    print(
        f"\n[STAGE: Token length check ({time.perf_counter() - t0:.2f}s)] "
        f"p50={tok_stats['p50']:.0f}, p95={tok_stats['p95']:.0f}, p99={tok_stats['p99']:.0f}, "
        f"max={tok_stats['max']:.0f}, >32={tok_stats['pct_gt_32']:.2f}% -> chosen max_seq_length={chosen_seq_len}"
    )

    # 2. Cached per-split embeddings (unique normalized texts)
    t0 = time.perf_counter()
    cache_dir = Path(cfg["model_b"]["cache_dir"])
    batch_size = int(cfg["model_b"]["batch_size"])
    enc_helper = EmbeddingCategorizer(
        model_name=model_name,
        max_seq_length=chosen_seq_len,
        batch_size=batch_size,
        use_tfidf=False,
        use_rules=False,
    )
    tr_embs, hit_tr, emb_t_tr, u_tr = enc_helper.encode_cached("train", train_norm, cache_dir)
    val_embs, _, emb_t_val, u_val = enc_helper.encode_cached("val", val_norm, cache_dir)
    test_embs, _, emb_t_test, u_test = enc_helper.encode_cached("final_test", test_norm, cache_dir)
    ho_embs, _, emb_t_ho, u_ho = enc_helper.encode_cached("merchant_heldout", ho_norm, cache_dir)
    noisy_embs, _, emb_t_noisy, u_noisy = enc_helper.encode_cached(
        "noisy_sim_test", noisy_norm, cache_dir
    )
    total_emb_time = time.perf_counter() - t0
    print(
        f"[STAGE: Embeddings ({total_emb_time:.2f}s)] "
        f"unique/total: train={u_tr}/{len(train_norm)}, val={u_val}/{len(val_norm)}, "
        f"final_test={u_test}/{len(test_norm)}, heldout={u_ho}/{len(ho_norm)}, noisy={u_noisy}/{len(noisy_norm)}"
    )

    w_mask = train_df["is_india_like"].astype(bool) | (
        train_df["source_dataset"].astype(str) == "lumen_simulator"
    )
    weights_2x = np.where(w_mask, 2.0, 1.0)
    india_mask = test_df["is_india_like"].astype(bool).to_numpy()
    sim_mask = (test_df["source_dataset"].astype(str) == "lumen_simulator").to_numpy()

    guard.setup_mlflow(cfg["mlflow"]["experiment_name"])
    model_dir = guard.scratch_dir(cfg["outputs"]["model_dir"])
    hw = f"CPU ({platform.processor() or platform.machine()})"

    specs = [
        ("A: TF-IDF + LinearSVC", "Unweighted", "a", "svc", False, None),
        ("A: TF-IDF + LinearSVC", "Weighted (2x)", "a", "svc", False, weights_2x),
        ("B: MiniLM-L6-v2 + LR", "Unweighted", "b", "lr", False, None),
        ("B: MiniLM-L6-v2 + LR", "Weighted (2x)", "b", "lr", False, weights_2x),
        ("B: MiniLM-L6-v2 + LinearSVC", "Unweighted", "b", "svc", False, None),
        ("B: MiniLM-L6-v2 + LinearSVC", "Weighted (2x)", "b", "svc", False, weights_2x),
        ("B+: TF-IDF + MiniLM + LR", "Unweighted", "b+", "lr", True, None),
        ("B+: TF-IDF + MiniLM + LinearSVC", "Unweighted", "b+", "svc", True, None),
    ]

    rows: list[dict[str, Any]] = []
    best_val_f1 = -1.0
    best_name = ""
    best_preds_test: list[tuple[str, float, list[str]]] = []
    best_preds_ho: list[tuple[str, float, list[str]]] = []

    t_models = time.perf_counter()
    for name, mix, kind, clf_type, use_tfidf, sw in specs:
        with mlflow.start_run(run_name=f"{name} [{mix}]"):
            t_start = time.perf_counter()
            if kind == "a":
                model: Any = TfidfCategorizer(classifier_type=clf_type, use_rules=True, random_state=42)  # type: ignore[arg-type]
                model.fit(
                    train_texts,
                    train_labels,
                    val_texts=val_texts,
                    val_labels=val_labels,
                    sample_weight=sw,
                )
                val_preds = [p[0] for p in model.predict(val_texts)]
                test_preds_full = model.predict(test_texts)
                ho_preds_full = model.predict(ho_texts)
                noisy_preds_full = model.predict(noisy_texts)
                emb_t = 0.0
            else:
                model = EmbeddingCategorizer(
                    model_name=model_name,
                    max_seq_length=chosen_seq_len,
                    batch_size=batch_size,
                    classifier_type=clf_type,  # type: ignore[arg-type]
                    use_tfidf=use_tfidf,
                    use_rules=True,
                    random_state=42,
                )
                model.fit(
                    train_texts,
                    train_labels,
                    val_texts=val_texts,
                    val_labels=val_labels,
                    train_embs=tr_embs,
                    val_embs=val_embs,
                    sample_weight=sw,
                )
                val_preds = [p[0] for p in model.predict(val_texts, embs=val_embs)]
                test_preds_full = model.predict(test_texts, embs=test_embs)
                ho_preds_full = model.predict(ho_texts, embs=ho_embs)
                noisy_preds_full = model.predict(noisy_texts, embs=noisy_embs)
                emb_t = emb_t_tr

            train_time_s = time.perf_counter() - t_start
            val_m = evaluate_predictions(val_labels, val_preds)

            y_pred = [p[0] for p in test_preds_full]
            full_m = evaluate_predictions(test_labels, y_pred, compute_ci=True)
            india_m = evaluate_predictions(
                [test_labels[i] for i in range(len(test_labels)) if india_mask[i]],
                [y_pred[i] for i in range(len(y_pred)) if india_mask[i]],
                compute_ci=True,
            )
            sim_m = evaluate_predictions(
                [test_labels[i] for i in range(len(test_labels)) if sim_mask[i]],
                [y_pred[i] for i in range(len(y_pred)) if sim_mask[i]],
            )
            ho_m = evaluate_predictions(ho_labels, [p[0] for p in ho_preds_full])
            noisy_m = evaluate_predictions(noisy_labels, [p[0] for p in noisy_preds_full])

            b1_ms, b64_ms = _measure_batch_latency(model, test_texts)
            slug = f"{kind}_{clf_type}_{mix.lower().replace(' ', '_').replace('(', '').replace(')', '')}"
            art_path = model_dir / f"{slug}.joblib"
            model.save(art_path)
            size_mb = art_path.stat().st_size / (1024 * 1024)

            rows.append(
                {
                    "model": name,
                    "mix": mix,
                    "full_f1": f"{full_m.macro_f1:.4f} ({full_m.ci_low:.3f}-{full_m.ci_high:.3f})",
                    "weighted_f1": f"{full_m.weighted_f1:.4f}",
                    "no_others_f1": f"{full_m.macro_f1_no_others:.4f}",
                    "india_f1": f"{india_m.macro_f1:.4f} ({india_m.ci_low:.3f}-{india_m.ci_high:.3f})",
                    "sim_f1": f"{sim_m.macro_f1:.4f}",
                    "heldout_f1": f"{ho_m.macro_f1:.4f}",
                    "noisy_f1": f"{noisy_m.macro_f1:.4f}",
                    "lat_b1": f"{b1_ms:.2f}",
                    "lat_b64": f"{b64_ms:.2f}",
                    "size_mb": f"{size_mb:.2f}" + (" (+90MB MiniLM)" if kind != "a" else ""),
                    "emb_s": f"{emb_t:.1f}",
                    "train_s": f"{train_time_s:.1f}",
                }
            )
            print(
                f"  Finished {name} [{mix}] in {train_time_s:.2f}s | Val F1={val_m.macro_f1:.4f} | Test F1={full_m.macro_f1:.4f} | Heldout F1={ho_m.macro_f1:.4f}"
            )

            if val_m.macro_f1 > best_val_f1:
                best_val_f1 = val_m.macro_f1
                best_name = f"{name} [{mix}]"
                best_preds_test = test_preds_full
                best_preds_ho = ho_preds_full

    print(f"[STAGE: Train & evaluate 8 models] {time.perf_counter() - t_models:.2f}s")

    best_y_pred = [p[0] for p in best_preds_test]
    best_confs = [p[1] for p in best_preds_test]
    rc_splits = [
        ("Full Test", test_labels, best_y_pred, best_confs),
        (
            f"india_like (n={int(india_mask.sum())})",
            [test_labels[i] for i in range(len(test_labels)) if india_mask[i]],
            [best_y_pred[i] for i in range(len(best_y_pred)) if india_mask[i]],
            [best_confs[i] for i in range(len(best_confs)) if india_mask[i]],
        ),
        (
            f"simulator (n={int(sim_mask.sum())})",
            [test_labels[i] for i in range(len(test_labels)) if sim_mask[i]],
            [best_y_pred[i] for i in range(len(best_y_pred)) if sim_mask[i]],
            [best_confs[i] for i in range(len(best_confs)) if sim_mask[i]],
        ),
        (
            f"merchant_heldout (n={len(ho_labels)})",
            ho_labels,
            [p[0] for p in best_preds_ho],
            [p[1] for p in best_preds_ho],
        ),
    ]

    md = [
        "# Categorizer Model Comparison: A vs B vs B+ (Sealed Clean `final_test.parquet`)",
        "",
        f"> **Hardware**: {hw} | **max_seq_length**: {chosen_seq_len} (p99={tok_stats['p99']:.0f}, >32={tok_stats['pct_gt_32']:.2f}%) | **india_like test size**: {int(india_mask.sum())} | **merchant_heldout size**: {len(ho_labels)}",
        "",
        "| Model | Mix | Full Test Macro-F1 (95% CI) | Weighted-F1 | Macro-F1 (no Others) | `india_like` Macro-F1 (95% CI) | `simulator` Macro-F1 | Merchant-Heldout Macro-F1 | Noisy-Sim (3%) Macro-F1 | Lat b=1 (ms) | Lat b=64 (ms) | Size (MB) | Emb Time (s) | Train Time (s) |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in rows:
        md.append(
            f"| {r['model']} | {r['mix']} | {r['full_f1']} | {r['weighted_f1']} | {r['no_others_f1']} | "
            f"{r['india_f1']} | {r['sim_f1']} | {r['heldout_f1']} | {r['noisy_f1']} | "
            f"{r['lat_b1']} | {r['lat_b64']} | {r['size_mb']} | {r['emb_s']} | {r['train_s']} |"
        )

    md.extend(["", f"## Decision-Level Calibration — Best Model: `{best_name}`", ""])
    for s_name, yt, yp, cf in rc_splits:
        bands = confidence_band_shares(cf)
        md.append(
            f"### {s_name} — Bands: Auto (`>=0.85`): {bands['auto_apply']:.1f}% | "
            f"Review (`0.60-0.85`): {bands['review']:.1f}% | Suggest (`<0.60`): {bands['suggest_only']:.1f}%"
        )
        md.append("")
        md.append("| Threshold | Coverage (%) | Accuracy (>=thr) | Non-Others Precision (>=thr) |")
        md.append("| :---: | :---: | :---: | :---: |")
        for rc in _risk_coverage_rows(yt, yp, cf):
            md.append(
                f"| {rc['thr']:.2f} | {rc['cov']:.1f}% | {rc['acc']:.4f} | {rc['prec_no']:.4f} |"
            )
        md.append("")

    out_path = guard.path("ml/reports/categorizer_comparison.md")
    out_path.write_text("\n".join(md), encoding="utf-8")
    print(f"\n[TOTAL PIPELINE TIME] {time.perf_counter() - t_pipeline:.2f}s")
    print(f"Saved A vs B vs B+ comparison to {out_path}")
    guard.finalize()


if __name__ == "__main__":
    main()
