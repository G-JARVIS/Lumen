"""Retraining pipeline for transaction categorizer (CLI + Celery task entrypoint).

Promotion gate (ADR-0016), with every constant fixed here rather than fitted to a run:

* **Feedback check.** On the held-out part of the corrected merchants, the candidate must be right
  where production is wrong significantly more often than the reverse: one-sided exact binomial
  (McNemar) test on the discordant examples, ``p < FEEDBACK_ALPHA``.
* **Global check.** On the global validation set, macro-F1 must not fall by more than one paired
  bootstrap standard error, and no class may lose more than ``MAX_CLASS_DROP`` F1.

With fewer than ``min_merchants`` corrected merchants nothing is trained and the retrain is rejected
as "insufficient feedback".
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml
from ml.models.categorizer.feedback_rule import (
    DEFAULT_MIN_CORRECTIONS,
    DEFAULT_MIN_MERCHANTS,
    FeedbackRecord,
    HeldOutExample,
    eligible_feedback_groups,
    split_validated_feedback,
)
from ml.models.categorizer.prepare_data import apply_mapping_conventions
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.output_guard import OutputGuard, add_output_args, ensure_utf8_stdout
from sklearn.metrics import f1_score

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_TRAIN_PATH = _REPO_ROOT / "ml/data/processed/train_rebalanced.parquet"
_DEFAULT_VAL_PATH = _REPO_ROOT / "ml/data/processed/val_rebalanced.parquet"
_DEFAULT_FROZEN_TEST_PATH = _REPO_ROOT / "ml/data/frozen/final_test.parquet"
_DEFAULT_MAPPING_PATH = _REPO_ROOT / "ml/config/mapping.yaml"
_DEFAULT_CURRENT_ARTIFACT = _REPO_ROOT / "ml/artifacts/categorizer/model_a_v3.joblib"
_DEFAULT_ARTIFACTS_DIR = _REPO_ROOT / "ml/artifacts/categorizer"

MAX_CLASS_DROP = 0.03
FEEDBACK_ALPHA = 0.05
INSUFFICIENT_FEEDBACK = "insufficient feedback"
GATE_RULE = (
    f"feedback validation: one-sided exact binomial p < {FEEDBACK_ALPHA}; "
    f"global validation: delta_macro_f1 >= -1 bootstrap SE and min_class_delta >= -{MAX_CLASS_DROP}"
)

__all__ = [
    "DEFAULT_MIN_CORRECTIONS",
    "DEFAULT_MIN_MERCHANTS",
    "FeedbackRecord",
    "eligible_feedback_groups",
    "exact_improvement_p",
    "retrain_categorizer",
    "retrain_from_database",
]


def _evaluate_model(
    model: TfidfCategorizer,
    texts: list[str],
    labels: list[str],
) -> tuple[float, float, dict[str, float], list[str]]:
    preds = [p[0] for p in model.predict(texts)]
    macro = float(f1_score(labels, preds, average="macro", zero_division=0))
    weighted = float(f1_score(labels, preds, average="weighted", zero_division=0))
    unique_classes = sorted(set(labels))
    per_class_arr = f1_score(labels, preds, labels=unique_classes, average=None, zero_division=0)
    per_class = {
        cls: float(score) for cls, score in zip(unique_classes, per_class_arr, strict=True)
    }
    return macro, weighted, per_class, preds


def _paired_bootstrap_noise(
    y_true: list[str],
    cand_preds: list[str],
    cur_preds: list[str],
    *,
    n_bootstrap: int = 200,
    seed: int = 42,
) -> float:
    """Return 1-SE paired bootstrap noise of (macro_f1(cand) - macro_f1(cur))."""
    n = len(y_true)
    if n == 0:
        return 0.0
    yt = np.asarray(y_true)
    cp = np.asarray(cand_preds)
    bp = np.asarray(cur_preds)
    classes = sorted(set(y_true))
    rng = np.random.default_rng(seed)
    deltas = np.empty(n_bootstrap, dtype=float)
    for i in range(n_bootstrap):
        idx = rng.integers(0, n, size=n)
        f1_c = float(f1_score(yt[idx], cp[idx], labels=classes, average="macro", zero_division=0))
        f1_b = float(f1_score(yt[idx], bp[idx], labels=classes, average="macro", zero_division=0))
        deltas[i] = f1_c - f1_b
    return float(np.std(deltas, ddof=1)) if n_bootstrap > 1 else 0.0


def exact_improvement_p(candidate_only: int, production_only: int) -> float:
    """One-sided exact McNemar p-value that the candidate is better.

    Under the null, each discordant example is equally likely to favour either model, so the count
    favouring the candidate is Binomial(n, 0.5). Without discordant examples there is no evidence
    (1.0).
    """
    n = candidate_only + production_only
    return sum(math.comb(n, k) for k in range(candidate_only, n + 1)) / 2**n


def _feedback_check(
    candidate: TfidfCategorizer, production: TfidfCategorizer, held_out: list[HeldOutExample]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compare both models on the held-out corrections: summary metrics and per-example detail."""
    texts = [e.text for e in held_out]
    cand = [p[0] for p in candidate.predict(texts)] if texts else []
    prod = [p[0] for p in production.predict(texts)] if texts else []
    examples = [
        {
            "merchant": e.merchant,
            "text": e.text,
            "label": e.label,
            "production": p,
            "candidate": c,
            "seen_in_training": e.seen_in_training,
            "transactions": e.transactions,
        }
        for e, p, c in zip(held_out, prod, cand, strict=True)
    ]
    cand_ok = [c == e.label for e, c in zip(held_out, cand, strict=True)]
    prod_ok = [p == e.label for e, p in zip(held_out, prod, strict=True)]
    candidate_only = sum(c and not p for c, p in zip(cand_ok, prod_ok, strict=True))
    production_only = sum(p and not c for c, p in zip(cand_ok, prod_ok, strict=True))
    p_value = exact_improvement_p(candidate_only, production_only)
    n = len(held_out)
    summary = {
        "passed": p_value < FEEDBACK_ALPHA,
        "p_value": round(p_value, 6),
        "alpha": FEEDBACK_ALPHA,
        "examples": n,
        "examples_seen_in_training": sum(e.seen_in_training for e in held_out),
        "transactions": sum(e.transactions for e in held_out),
        "production_accuracy": round(sum(prod_ok) / n, 6) if n else None,
        "candidate_accuracy": round(sum(cand_ok) / n, 6) if n else None,
        "candidate_only_correct": candidate_only,
        "production_only_correct": production_only,
    }
    return summary, examples


def retrain_categorizer(
    *,
    train_texts: list[str],
    train_labels: list[str],
    val_texts: list[str],
    val_labels: list[str],
    test_texts: list[str] | None = None,
    test_labels: list[str] | None = None,
    feedback_samples: Sequence[FeedbackRecord] = (),
    min_corrections: int = DEFAULT_MIN_CORRECTIONS,
    min_merchants: int = DEFAULT_MIN_MERCHANTS,
    current_artifact_path: Path,
    output_dir: Path,
    candidate_version: str | None = None,
    n_bootstrap: int = 200,
    random_state: int = 42,
    always_save: bool = False,
) -> dict[str, Any]:
    """Train a candidate on base data + the training part of the feedback, then gate it.

    See the module docstring for the gate. Sealed final test metrics are computed for reporting
    only. With ``always_save`` the candidate is written even when rejected (the registry keeps every
    candidate as a version; only the gate moves the ``production`` alias).
    """
    version = candidate_version or f"v{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    split = split_validated_feedback(feedback_samples, min_corrections=min_corrections)
    feedback_info: dict[str, Any] = {
        "gate_rule": GATE_RULE,
        "candidate_version": version,
        "raw_feedback_rows": len(feedback_samples),
        "validated_feedback_rows": len(split.train) + sum(e.transactions for e in split.validation),
        "feedback_train_rows": len(split.train),
        "eligible_merchants": len(split.merchants),
        "min_corrections": min_corrections,
        "min_merchants": min_merchants,
    }
    if len(split.merchants) < min_merchants:
        return {
            **feedback_info,
            "promoted": False,
            "reasons": [INSUFFICIENT_FEEDBACK],
            "candidate_artifact_path": None,
        }

    # A gate needs something to compare with: fail before the expensive fit.
    production = TfidfCategorizer.load(current_artifact_path)
    candidate = TfidfCategorizer(
        classifier_type="svc",
        calibration_method="isotonic",
        use_rules=True,
        random_state=random_state,
    )
    candidate.fit(
        list(train_texts) + [t for t, _ in split.train],
        list(train_labels) + [lbl for _, lbl in split.train],
        val_texts=val_texts,
        val_labels=val_labels,
    )

    feedback_validation, examples = _feedback_check(candidate, production, split.validation)

    cand_macro, cand_weighted, cand_cls, cand_preds = _evaluate_model(
        candidate, val_texts, val_labels
    )
    prod_macro, prod_weighted, prod_cls, prod_preds = _evaluate_model(
        production, val_texts, val_labels
    )
    delta_macro = cand_macro - prod_macro
    noise = _paired_bootstrap_noise(
        val_labels, cand_preds, prod_preds, n_bootstrap=n_bootstrap, seed=random_state
    )
    class_deltas = {cls: round(cand_cls[cls] - prod_cls[cls], 6) for cls in cand_cls}
    min_class_delta = min(class_deltas.values(), default=0.0)

    reasons: list[str] = []
    if not feedback_validation["passed"]:
        reasons.append("no significant improvement on held-out feedback")
    if delta_macro < -noise:
        reasons.append("global validation macro-F1 fell by more than bootstrap noise")
    if min_class_delta < -MAX_CLASS_DROP:
        reasons.append("a class dropped more than 3 points on global validation")
    promoted = not reasons

    candidate_artifact_path = output_dir / f"model_a_{version}.joblib"
    saved = promoted or always_save
    if saved:
        if candidate_artifact_path.exists():
            # Never overwrite an existing (possibly committed / registered) model artifact.
            raise FileExistsError(f"Refusing to overwrite {candidate_artifact_path}")
        candidate.save(candidate_artifact_path)

    sealed_report: dict[str, float] | None = None
    if test_texts is not None and test_labels is not None:
        cand_test_macro, cand_test_weighted, _, _ = _evaluate_model(
            candidate, test_texts, test_labels
        )
        sealed_report = {
            "candidate_macro_f1": round(cand_test_macro, 6),
            "candidate_weighted_f1": round(cand_test_weighted, 6),
        }

    return {
        **feedback_info,
        "promoted": promoted,
        "reasons": reasons,
        "feedback_validation": feedback_validation,
        "feedback_examples": examples,
        "candidate_val_macro_f1": round(cand_macro, 6),
        "candidate_val_weighted_f1": round(cand_weighted, 6),
        "current_val_macro_f1": round(prod_macro, 6),
        "current_val_weighted_f1": round(prod_weighted, 6),
        "delta_macro_f1": round(delta_macro, 6),
        "bootstrap_noise_se": round(noise, 6),
        "min_class_delta": round(min_class_delta, 6),
        "class_deltas": class_deltas,
        "sealed_final_test_report": sealed_report,
        "candidate_artifact_path": str(candidate_artifact_path) if saved else None,
    }


def retrain_from_database(
    *,
    feedback_samples: Sequence[FeedbackRecord],
    min_corrections: int = DEFAULT_MIN_CORRECTIONS,
    min_merchants: int = DEFAULT_MIN_MERCHANTS,
    current_artifact_path: str | Path = _DEFAULT_CURRENT_ARTIFACT,
    train_path: Path = _DEFAULT_TRAIN_PATH,
    val_path: Path = _DEFAULT_VAL_PATH,
    frozen_test_path: Path = _DEFAULT_FROZEN_TEST_PATH,
    mapping_path: Path = _DEFAULT_MAPPING_PATH,
    output_dir: Path = _DEFAULT_ARTIFACTS_DIR,
    candidate_version: str | None = None,
    always_save: bool = False,
) -> dict[str, Any]:
    """Load processed + frozen datasets, combine with validated feedback, and run the gate."""
    mapping_cfg = yaml.safe_load(mapping_path.read_text(encoding="utf-8"))
    train_df = apply_mapping_conventions(pd.read_parquet(train_path), mapping_cfg)
    val_df = apply_mapping_conventions(pd.read_parquet(val_path), mapping_cfg)
    test_df = apply_mapping_conventions(pd.read_parquet(frozen_test_path), mapping_cfg)

    cur_path = Path(current_artifact_path)
    if not cur_path.is_absolute():
        cur_path = _REPO_ROOT / cur_path

    return retrain_categorizer(
        train_texts=train_df["description"].astype(str).tolist(),
        train_labels=train_df["category"].astype(str).tolist(),
        val_texts=val_df["description"].astype(str).tolist(),
        val_labels=val_df["category"].astype(str).tolist(),
        test_texts=test_df["description"].astype(str).tolist(),
        test_labels=test_df["category"].astype(str).tolist(),
        feedback_samples=feedback_samples,
        min_corrections=min_corrections,
        min_merchants=min_merchants,
        current_artifact_path=cur_path,
        output_dir=output_dir,
        candidate_version=candidate_version,
        always_save=always_save,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrain Lumen transaction categorizer.")
    parser.add_argument(
        "--feedback-csv",
        type=Path,
        default=None,
        help="CSV columns: user_id, merchant_norm, description, user_label, txn_id (optional).",
    )
    parser.add_argument(
        "--min-corrections",
        type=int,
        default=DEFAULT_MIN_CORRECTIONS,
        help="Corrections of one merchant to the same label needed before it is used (default: 3).",
    )
    parser.add_argument(
        "--min-merchants",
        type=int,
        default=DEFAULT_MIN_MERCHANTS,
        help="Distinct corrected merchants needed before anything is trained (default: 5).",
    )
    parser.add_argument(
        "--current-artifact",
        type=Path,
        default=_DEFAULT_CURRENT_ARTIFACT,
        help="Path to current active model joblib artifact.",
    )
    add_output_args(parser)
    args = parser.parse_args()
    ensure_utf8_stdout()
    guard = OutputGuard.from_args("categorizer_retrain", args)

    feedback_records: list[FeedbackRecord] = []
    if args.feedback_csv is not None and args.feedback_csv.is_file():
        fb_df = pd.read_csv(args.feedback_csv, dtype=str, keep_default_na=False)
        for idx, row in fb_df.iterrows():
            uid = str(row.get("user_id", f"user-{idx}")).strip()
            merchant = str(row.get("merchant_norm", row.get("description", ""))).strip()
            desc = str(row.get("description", merchant)).strip()
            lbl = str(row.get("user_label", "")).strip()
            if merchant and lbl:
                feedback_records.append(
                    FeedbackRecord(
                        user_id=uid,
                        merchant_norm=merchant,
                        description=desc,
                        user_label=lbl,
                        txn_id=str(row.get("txn_id", "")).strip(),
                    )
                )

    guard.log_params(
        min_corrections=args.min_corrections,
        min_merchants=args.min_merchants,
        feedback_rows=len(feedback_records),
    )
    guard.log_data(
        _DEFAULT_TRAIN_PATH,
        _DEFAULT_VAL_PATH,
        _DEFAULT_FROZEN_TEST_PATH,
        _DEFAULT_MAPPING_PATH,
        args.current_artifact,
        *([args.feedback_csv] if args.feedback_csv is not None else []),
    )
    result = retrain_from_database(
        feedback_samples=feedback_records,
        min_corrections=args.min_corrections,
        min_merchants=args.min_merchants,
        current_artifact_path=args.current_artifact,
        output_dir=guard.scratch_dir(_DEFAULT_ARTIFACTS_DIR),
    )
    guard.log_metrics(result)
    print(json.dumps(result, indent=2))
    guard.finalize()


if __name__ == "__main__":
    main()
