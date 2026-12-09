"""Retraining pipeline for transaction categorizer (CLI + Celery task entrypoint)."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml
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
DEFAULT_MIN_DISTINCT_USERS = 3


@dataclass(frozen=True, slots=True)
class FeedbackRecord:
    """Single user feedback record used for consensus filtering."""

    user_id: str
    merchant_norm: str
    description: str
    user_label: str


def filter_validated_feedback(
    records: Sequence[FeedbackRecord],
    *,
    min_distinct_users: int = DEFAULT_MIN_DISTINCT_USERS,
) -> list[tuple[str, str]]:
    """Keep only feedback where >= min_distinct_users agreed on (merchant_norm, user_label)."""
    grouped: dict[tuple[str, str], list[FeedbackRecord]] = defaultdict(list)
    for rec in records:
        key_merchant = rec.merchant_norm.strip().lower()
        key_label = rec.user_label.strip()
        if not key_merchant or not key_label:
            continue
        grouped[(key_merchant, key_label)].append(rec)

    validated: list[tuple[str, str]] = []
    for (_merchant, label), items in grouped.items():
        distinct_users = {item.user_id for item in items}
        if len(distinct_users) >= min_distinct_users:
            for item in items:
                text = (item.description or item.merchant_norm).strip()
                if text:
                    validated.append((text, label))
    return validated


def _evaluate_model(
    model: TfidfCategorizer,
    texts: list[str],
    labels: list[str],
) -> tuple[float, float, dict[str, float], list[str]]:
    preds = [p[0] for p in model.predict(texts)]
    macro = float(f1_score(labels, preds, average="macro", zero_division=0))
    weighted = float(f1_score(labels, preds, average="weighted", zero_division=0))
    unique_classes = sorted(set(labels))
    per_class_arr = f1_score(
        labels, preds, labels=unique_classes, average=None, zero_division=0
    )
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


def retrain_categorizer(
    *,
    train_texts: list[str],
    train_labels: list[str],
    val_texts: list[str],
    val_labels: list[str],
    test_texts: list[str] | None = None,
    test_labels: list[str] | None = None,
    feedback_samples: list[tuple[str, str]] | Sequence[FeedbackRecord] = (),
    min_distinct_users: int = DEFAULT_MIN_DISTINCT_USERS,
    current_artifact_path: Path,
    output_dir: Path,
    candidate_version: str | None = None,
    n_bootstrap: int = 200,
    random_state: int = 42,
) -> dict[str, Any]:
    """Train candidate on base + validated feedback, gate on val set, report sealed test.

    Promotion rule (evaluated strictly on the validation set):
    1. ``delta_macro_f1 > bootstrap_noise`` (paired bootstrap 1-SE of macro-F1 delta), AND
    2. ``min_class_delta >= -0.03`` (no class drops more than 3 percentage points).
    Sealed final test metrics are computed for reporting only, never for gating.
    """
    if feedback_samples and isinstance(feedback_samples[0], FeedbackRecord):
        validated_pairs = filter_validated_feedback(
            feedback_samples,  # type: ignore[arg-type]
            min_distinct_users=min_distinct_users,
        )
        raw_feedback_count = len(feedback_samples)
    else:
        validated_pairs = [
            (str(t), str(lbl))
            for t, lbl in feedback_samples  # type: ignore[misc]
            if str(t).strip() and str(lbl).strip()
        ]
        raw_feedback_count = len(validated_pairs)

    combined_texts = list(train_texts) + [t for t, _ in validated_pairs]
    combined_labels = list(train_labels) + [lbl for _, lbl in validated_pairs]

    candidate = TfidfCategorizer(
        classifier_type="svc",
        calibration_method="isotonic",
        use_rules=True,
        random_state=random_state,
    )
    candidate.fit(
        combined_texts,
        combined_labels,
        val_texts=val_texts,
        val_labels=val_labels,
    )
    cand_val_macro, cand_val_weighted, cand_val_cls, cand_val_preds = _evaluate_model(
        candidate, val_texts, val_labels
    )

    has_current = current_artifact_path.is_file()
    if has_current:
        current_model = TfidfCategorizer.load(current_artifact_path)
        cur_val_macro, cur_val_weighted, cur_val_cls, cur_val_preds = _evaluate_model(
            current_model, val_texts, val_labels
        )
        delta_macro = cand_val_macro - cur_val_macro
        bootstrap_noise = _paired_bootstrap_noise(
            val_labels,
            cand_val_preds,
            cur_val_preds,
            n_bootstrap=n_bootstrap,
            seed=random_state,
        )
        class_deltas = {
            cls: round(cand_val_cls[cls] - cur_val_cls.get(cls, 0.0), 6)
            for cls in cand_val_cls
        }
        min_class_delta = min(class_deltas.values()) if class_deltas else 0.0
        promoted = (delta_macro > bootstrap_noise) and (min_class_delta >= -MAX_CLASS_DROP)
    else:
        cur_val_macro = -1.0
        cur_val_weighted = -1.0
        delta_macro = cand_val_macro
        bootstrap_noise = 0.0
        class_deltas = {cls: round(score, 6) for cls, score in cand_val_cls.items()}
        min_class_delta = 0.0
        promoted = True

    version = candidate_version or f"v{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    candidate_artifact_path = output_dir / f"model_a_{version}.joblib"
    if promoted:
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
        "promoted": promoted,
        "gate_rule": "delta_macro_f1 > bootstrap_1se AND min_class_delta >= -0.03 (val set)",
        "candidate_version": version,
        "candidate_val_macro_f1": round(cand_val_macro, 6),
        "candidate_val_weighted_f1": round(cand_val_weighted, 6),
        "current_val_macro_f1": round(cur_val_macro, 6),
        "current_val_weighted_f1": round(cur_val_weighted, 6),
        "delta_macro_f1": round(delta_macro, 6),
        "bootstrap_noise_se": round(bootstrap_noise, 6),
        "min_class_delta": round(min_class_delta, 6),
        "class_deltas": class_deltas,
        "raw_feedback_rows": raw_feedback_count,
        "validated_feedback_rows": len(validated_pairs),
        "min_distinct_users": min_distinct_users,
        "sealed_final_test_report": sealed_report,
        "candidate_artifact_path": str(candidate_artifact_path) if promoted else None,
    }


def retrain_from_database(
    *,
    feedback_samples: list[tuple[str, str]] | Sequence[FeedbackRecord],
    min_distinct_users: int = DEFAULT_MIN_DISTINCT_USERS,
    current_artifact_path: str | Path = _DEFAULT_CURRENT_ARTIFACT,
    train_path: Path = _DEFAULT_TRAIN_PATH,
    val_path: Path = _DEFAULT_VAL_PATH,
    frozen_test_path: Path = _DEFAULT_FROZEN_TEST_PATH,
    mapping_path: Path = _DEFAULT_MAPPING_PATH,
    output_dir: Path = _DEFAULT_ARTIFACTS_DIR,
) -> dict[str, Any]:
    """Load processed + frozen datasets, combine with validated feedback, and run val gate."""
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
        min_distinct_users=min_distinct_users,
        current_artifact_path=cur_path,
        output_dir=output_dir,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrain Lumen transaction categorizer.")
    parser.add_argument(
        "--feedback-csv",
        type=Path,
        default=None,
        help="Optional CSV with columns 'user_id', 'merchant_norm', 'description', 'user_label'.",
    )
    parser.add_argument(
        "--min-distinct-users",
        type=int,
        default=DEFAULT_MIN_DISTINCT_USERS,
        help="Minimum distinct users correcting a merchant->label for global retraining (default: 3).",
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
        fb_df = pd.read_csv(args.feedback_csv)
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
                    )
                )

    result = retrain_from_database(
        feedback_samples=feedback_records,
        min_distinct_users=args.min_distinct_users,
        current_artifact_path=args.current_artifact,
        output_dir=guard.scratch_dir(_DEFAULT_ARTIFACTS_DIR),
    )
    print(json.dumps(result, indent=2))
    guard.finalize()


if __name__ == "__main__":
    main()
