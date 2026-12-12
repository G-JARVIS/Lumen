"""Evaluation-only measurement of the shipped categoriser artifact (model_a_v3).

Unlike ``finalize_v3`` (which retrains and re-seals ``final_test.parquet``), this script trains
nothing that ships and writes no data: it loads the committed artifact and the sealed test sets and
measures them.

- Size of the artifact on disk; CPU latency of ``predict([text])`` (batch of 1).
- Accuracy and macro-F1 on the sealed ``final_test`` (full, india_like, india_like non-simulator,
  simulator) and on the 50-merchant held-out set, each with a cluster-bootstrap 95% CI
  (clusters: normalised description text; merchant for the held-out set).
- Paired A-vs-B difference in macro-F1 (A = shipped artifact, B = MiniLM-L6-v2 + LR retrained
  exactly as ``finalize_v3`` does, from the cached v3 embeddings), paired bootstrap over clusters.
- Review-policy bands (auto / review / suggest) as the API assigns them: confidence + margin,
  ambiguous-merchant block, unseen-merchant score against the model's training vocabulary (0 for
  rule hits), thresholds from ``ml/config/categorizer_thresholds.yaml``. The frozen data records no
  direction, so no row has a direction conflict; a fresh user has no overrides or seen merchants.

Usage: python -m ml.models.categorizer.eval_v3 [--promote [--yes]]
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import statistics
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import sklearn
import yaml
from ml.features.text import normalize_text
from ml.models.categorizer.close_phase5 import _paired_merchant_bootstrap
from ml.models.categorizer.embedding_model import EmbeddingCategorizer
from ml.models.categorizer.interface import (
    _BOILERPLATE_TOKENS,
    ConfidenceBand,
    assign_confidence_band,
    compute_unseen_score,
    is_ambiguous_merchant,
    load_ambiguous_merchants,
    load_categorizer_thresholds,
)
from ml.models.categorizer.prepare_data import apply_mapping_conventions
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.output_guard import standard_guard
from sklearn.metrics import accuracy_score, f1_score

MODEL_PATH = Path("ml/artifacts/categorizer/model_a_v3.joblib")
FINAL_TEST = Path("ml/data/frozen/final_test.parquet")
FINAL_TEST_SHA = Path("ml/data/frozen/final_test.sha256")
HELDOUT = Path("ml/data/processed/test_merchant_heldout.parquet")
TRAIN = Path("ml/data/processed/train_rebalanced.parquet")
VAL = Path("ml/data/processed/val_rebalanced.parquet")
MAPPING = Path("ml/config/mapping.yaml")
EMB_CACHE = Path("ml/artifacts/categorizer/embeddings")
REPORT_MD = Path("ml/reports/categorizer_v3_eval.md")
REPORT_JSON = Path("ml/reports/categorizer_v3_eval.json")

N_BOOT = 1000
SEED = 42
LATENCY_SAMPLE = 1000
LATENCY_WARMUP = 50


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cluster_bootstrap(
    y_true: list[str], y_pred: list[str], clusters: list[str]
) -> dict[str, float]:
    """Point estimates and 95% percentile CIs for accuracy and macro-F1, resampling clusters
    (same scheme as ``finalize_model_a.cluster_bootstrap_ci``; both metrics share resamples)."""
    rng = np.random.default_rng(SEED)
    groups: dict[str, list[int]] = {}
    for i, c in enumerate(clusters):
        groups.setdefault(c, []).append(i)
    members = [np.asarray(v) for v in groups.values()]
    yt, yp = np.asarray(y_true), np.asarray(y_pred)
    accs = np.empty(N_BOOT)
    f1s = np.empty(N_BOOT)
    for b in range(N_BOOT):
        pick = rng.integers(0, len(members), size=len(members))
        idx = np.concatenate([members[k] for k in pick])
        accs[b] = accuracy_score(yt[idx], yp[idx])
        f1s[b] = f1_score(yt[idx], yp[idx], average="macro", zero_division=0)
    return {
        "n": len(yt),
        "clusters": len(members),
        "accuracy": float(accuracy_score(yt, yp)),
        "accuracy_ci": [float(np.percentile(accs, 2.5)), float(np.percentile(accs, 97.5))],
        "macro_f1": float(f1_score(yt, yp, average="macro", zero_division=0)),
        "macro_f1_ci": [float(np.percentile(f1s, 2.5)), float(np.percentile(f1s, 97.5))],
    }


def train_vocab(model: TfidfCategorizer) -> frozenset[str]:
    """Same token set the API derives (``lumen_api.services.ml_service._extract_train_vocab``)."""
    vocab: set[str] = set()
    for name, vec in getattr(model.vectorizer, "transformer_list", []):
        if name == "word":
            for tok in getattr(vec, "vocabulary_", {}):
                if (
                    isinstance(tok, str)
                    and " " not in tok
                    and len(tok) >= 3
                    and tok.isalpha()
                    and tok not in _BOILERPLATE_TOKENS
                ):
                    vocab.add(tok)
    return frozenset(vocab)


def policy_bands(
    texts: list[str], labels: list[str], preds: list[Any], vocab: frozenset[str]
) -> dict[str, Any]:
    thresholds = load_categorizer_thresholds()
    ambiguous = load_ambiguous_merchants()
    bands: list[ConfidenceBand] = []
    for text, p in zip(texts, preds, strict=True):
        feats = list(p.top_features)
        rule_hit = bool(feats and feats[0].startswith("rule:") and feats[0] != "rule:unmatched")
        unseen = 0.0 if rule_hit else compute_unseen_score(text, vocab)
        bands.append(
            assign_confidence_band(
                p.confidence,
                margin=p.margin,
                unseen_score=unseen,
                is_ambiguous=is_ambiguous_merchant(text, ambiguous),
                direction_conflict=False,
                thresholds=thresholds,
            )
        )
    correct = np.array([p.label == y for p, y in zip(preds, labels, strict=True)])
    out: dict[str, Any] = {"n": len(preds)}
    for band in ConfidenceBand:
        m = np.array([b is band for b in bands])
        out[band.value] = {
            "count": int(m.sum()),
            "share": float(m.mean()),
            "precision": float(correct[m].mean()) if m.any() else None,
        }
    errors = int((~correct).sum())
    auto = np.array([b is ConfidenceBand.AUTO_APPLY for b in bands])
    out["errors"] = errors
    out["errors_outside_auto"] = int((~correct & ~auto).sum())
    return out


def measure_latency(model: TfidfCategorizer, texts: list[str]) -> dict[str, Any]:
    rng = np.random.default_rng(SEED)
    sample = [texts[i] for i in rng.choice(len(texts), size=LATENCY_SAMPLE, replace=False)]
    for t in sample[:LATENCY_WARMUP]:
        model.predict([t])
    times_ms: list[float] = []
    for t in sample:
        t0 = time.perf_counter()
        model.predict([t])
        times_ms.append((time.perf_counter() - t0) * 1000.0)
    times_ms.sort()
    rule_hits = sum(
        1
        for p in model.predict_detailed(sample)
        if p.top_features[:1] and p.top_features[0].startswith("rule:")
    )
    return {
        "calls": len(times_ms),
        "warmup_calls": LATENCY_WARMUP,
        "mean_ms": statistics.fmean(times_ms),
        "median_ms": statistics.median(times_ms),
        "p95_ms": times_ms[int(0.95 * len(times_ms)) - 1],
        "rule_hit_share": rule_hits / len(sample),
    }


def model_b_predictions(
    train_df: pd.DataFrame, val_df: pd.DataFrame, sets: dict[str, list[str]]
) -> dict[str, list[str]]:
    """Model B as finalize_v3 trains it; every embedding must come from the v3 cache."""
    model_b = EmbeddingCategorizer(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        max_seq_length=32,
        batch_size=128,
        classifier_type="lr",
        use_tfidf=False,
        use_rules=True,
        random_state=42,
    )

    def cached(name: str, texts: list[str]) -> np.ndarray:
        embs, hit, _, _ = model_b.encode_cached(name, [normalize_text(t) for t in texts], EMB_CACHE)
        if not hit:
            raise RuntimeError(f"embedding cache miss for {name}: inputs differ from finalize_v3")
        return embs

    tr_t = train_df["description"].astype(str).tolist()
    va_t = val_df["description"].astype(str).tolist()
    model_b.fit(
        tr_t,
        train_df["category"].astype(str).tolist(),
        val_texts=va_t,
        val_labels=val_df["category"].astype(str).tolist(),
        train_embs=cached("train_v3", tr_t),
        val_embs=cached("val_v3", va_t),
    )
    return {
        cache_name: [p[0] for p in model_b.predict(texts, embs=cached(cache_name, texts))]
        for cache_name, texts in sets.items()
    }


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("categorizer_eval_v3", argv, __doc__ or "")
    sealed_sha = FINAL_TEST_SHA.read_text(encoding="utf-8").split()[0]
    actual_sha = _sha256(FINAL_TEST)
    if sealed_sha != actual_sha:
        raise SystemExit(f"final_test.parquet sha256 {actual_sha} != sealed {sealed_sha}")

    model = TfidfCategorizer.load(MODEL_PATH)
    mapping_cfg = yaml.safe_load(MAPPING.read_text(encoding="utf-8"))
    test = pd.read_parquet(FINAL_TEST)
    heldout = apply_mapping_conventions(pd.read_parquet(HELDOUT), mapping_cfg)

    res: dict[str, Any] = {
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip(),
        "model": str(MODEL_PATH).replace("\\", "/"),
        "model_sha256": _sha256(MODEL_PATH),
        "final_test_sha256": actual_sha,
        "env": {
            "cpu": platform.processor(),
            "logical_cpus": os.cpu_count(),
            "python": platform.python_version(),
            "sklearn": sklearn.__version__,
        },
    }

    size = MODEL_PATH.stat().st_size
    res["size"] = {"bytes": size, "mib": size / 2**20, "mb": size / 1e6}

    test_texts = test["description"].astype(str).tolist()
    res["latency_batch1"] = measure_latency(model, test_texts)
    print("latency", res["latency_batch1"])

    test_labels = test["category"].astype(str).tolist()
    test_preds = model.predict_detailed(test_texts)
    test_yp = [p.label for p in test_preds]
    test_clusters = [normalize_text(t) for t in test_texts]
    ho_texts = heldout["description"].astype(str).tolist()
    ho_labels = heldout["category"].astype(str).tolist()
    ho_preds = model.predict_detailed(ho_texts)
    ho_yp = [p.label for p in ho_preds]
    ho_clusters = heldout["merchant_norm"].astype(str).tolist()

    india = test["is_india_like"].astype(bool).to_numpy()
    sim = (test["source_dataset"].astype(str) == "lumen_simulator").to_numpy()
    masks = {
        "final_test (full)": np.ones(len(test), dtype=bool),
        "final_test india_like": india,
        "final_test india_like (non-simulator)": india & ~sim,
        "final_test simulator": sim,
    }

    def take(seq: list[Any], m: np.ndarray) -> list[Any]:
        return [seq[i] for i in np.flatnonzero(m)]

    res["metrics"] = {
        name: cluster_bootstrap(take(test_labels, m), take(test_yp, m), take(test_clusters, m))
        for name, m in masks.items()
    }
    res["metrics"]["merchant_heldout (50 merchants)"] = cluster_bootstrap(
        ho_labels, ho_yp, ho_clusters
    )
    for k, v in res["metrics"].items():
        print(k, v)

    vocab = train_vocab(model)
    res["review_policy"] = {
        "thresholds": yaml.safe_load(
            Path("ml/config/categorizer_thresholds.yaml").read_text(encoding="utf-8")
        ),
        **{
            name: policy_bands(
                take(test_texts, m), take(test_labels, m), take(test_preds, m), vocab
            )
            for name, m in masks.items()
            if name != "final_test simulator"
        },
        "merchant_heldout (50 merchants)": policy_bands(ho_texts, ho_labels, ho_preds, vocab),
    }

    mapping = yaml.safe_load(MAPPING.read_text(encoding="utf-8"))
    train_df = apply_mapping_conventions(pd.read_parquet(TRAIN), mapping)
    val_df = apply_mapping_conventions(pd.read_parquet(VAL), mapping)
    b = model_b_predictions(train_df, val_df, {"ho_v3": ho_texts, "test_v3": test_texts})
    paired: dict[str, Any] = {}
    for name, yt, ya, yb, cl in [
        ("merchant_heldout (50 merchants)", ho_labels, ho_yp, b["ho_v3"], ho_clusters),
        ("final_test (full)", test_labels, test_yp, b["test_v3"], test_clusters),
        (
            "final_test india_like",
            take(test_labels, india),
            take(test_yp, india),
            take(b["test_v3"], india),
            take(test_clusters, india),
        ),
    ]:
        diff, lo, hi = _paired_merchant_bootstrap(yt, ya, yb, cl)
        paired[name] = {
            "a_macro_f1": float(f1_score(yt, ya, average="macro", zero_division=0)),
            "b_macro_f1": float(f1_score(yt, yb, average="macro", zero_division=0)),
            "diff_a_minus_b": diff,
            "ci95": [lo, hi],
            "n_boot": 500,
        }
    res["paired_a_vs_b"] = paired
    print("paired", paired)

    guard.log_params(model=str(MODEL_PATH), n_boot=N_BOOT, seed=SEED)
    guard.log_data(MODEL_PATH, FINAL_TEST, HELDOUT, TRAIN, VAL, MAPPING)
    guard.log_metrics(res)
    guard.path(REPORT_JSON).write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    guard.path(REPORT_MD).write_text(render_markdown(res), encoding="utf-8")
    print(render_markdown(res))
    guard.finalize()


def _ci(v: list[float]) -> str:
    return f"{v[0]:.4f}–{v[1]:.4f}"


def render_markdown(r: dict[str, Any]) -> str:
    lat, size = r["latency_batch1"], r["size"]
    lines = [
        "# Categoriser v3: evaluation of the shipped artifact",
        "",
        f"Measured {r['measured_at']} at `{r['git_commit']}` by "
        "`python -m ml.models.categorizer.eval_v3`. Artifact "
        f"`{r['model']}` (sha256 `{r['model_sha256'][:16]}…`), sealed `final_test.parquet` "
        f"(sha256 `{r['final_test_sha256'][:16]}…`, verified against `final_test.sha256`). "
        "Nothing is retrained except Model B, which is used only for the A-vs-B comparison. "
        "Predictions are made without a direction, because the frozen data does not record one.",
        "",
        "## Size and latency",
        "",
        f"- Artifact size: {size['bytes']:,} bytes = {size['mib']:.2f} MiB ({size['mb']:.2f} MB).",
        f"- CPU latency, `predict([text])` (batch of 1), {lat['calls']} seeded `final_test` rows "
        f"after {lat['warmup_calls']} warm-up calls: mean {lat['mean_ms']:.2f} ms, median "
        f"{lat['median_ms']:.2f} ms, p95 {lat['p95_ms']:.2f} ms. "
        f"{100 * lat['rule_hit_share']:.1f}% of the sample hit the rules layer. "
        f"CPU: {r['env']['cpu']}, {r['env']['logical_cpus']} logical CPUs.",
        "",
        f"## Accuracy and macro-F1 (cluster bootstrap, {N_BOOT} resamples, 95% percentile CI)",
        "",
        "Clusters are unique normalised description texts; for the held-out set they are "
        "merchants.",
        "",
        "| Slice | n | Clusters | Accuracy (95% CI) | Macro-F1 (95% CI) |",
        "|---|---:|---:|---|---|",
    ]
    for name, m in r["metrics"].items():
        lines.append(
            f"| {name} | {m['n']:,} | {m['clusters']:,} | {m['accuracy']:.4f} "
            f"({_ci(m['accuracy_ci'])}) | {m['macro_f1']:.4f} ({_ci(m['macro_f1_ci'])}) |"
        )
    lines += [
        "",
        "## Paired A-vs-B difference in macro-F1 (paired cluster bootstrap, 500 resamples)",
        "",
        "A = shipped TF-IDF + LinearSVC artifact; B = MiniLM-L6-v2 + LR, retrained as in "
        "`finalize_v3` from the cached v3 embeddings.",
        "",
        "| Slice | A macro-F1 | B macro-F1 | A − B (95% CI) |",
        "|---|---:|---:|---|",
    ]
    for name, p in r["paired_a_vs_b"].items():
        lines.append(
            f"| {name} | {p['a_macro_f1']:.4f} | {p['b_macro_f1']:.4f} | "
            f"{p['diff_a_minus_b']:+.4f} ({p['ci95'][0]:+.4f} to {p['ci95'][1]:+.4f}) |"
        )
    th = r["review_policy"]["thresholds"]
    lines += [
        "",
        f"## Review policy (thresholds v{th['version']}, as the API assigns bands)",
        "",
        f"Auto needs confidence ≥ {th['auto_confidence_min']}, margin ≥ {th['auto_margin_min']}, "
        f"unseen score ≤ {th['unseen_score_max']} and no ambiguous merchant; suggest is "
        f"confidence < {th['suggest_floor']}; everything else is review. Precision = share of the "
        "band's predictions that match the gold label. Fresh user: no overrides, no seen "
        "merchants.",
        "",
        "| Slice | n | Auto share (precision) | Review share (precision) "
        "| Suggest share (precision) | Errors outside auto |",
        "|---|---:|---|---|---|---|",
    ]
    for name, p in r["review_policy"].items():
        if name == "thresholds":
            continue

        def cell(b: dict[str, Any]) -> str:
            prec = "—" if b["precision"] is None else f"{b['precision']:.4f}"
            return f"{100 * b['share']:.1f}% ({prec}; n={b['count']:,})"

        lines.append(
            f"| {name} | {p['n']:,} | {cell(p['auto_apply'])} | {cell(p['review'])} | "
            f"{cell(p['suggest_only'])} | {p['errors_outside_auto']}/{p['errors']} |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
