"""Before/after evaluation of direction-aware categorisation (Phase 9b).

"Before" is the shipped behaviour (no direction). "After" restricts labels by direction
(credit: Income/Transfers/Investments/Others; debit: everything but Income). Same model
artifact, same rows, one run.

Where the direction comes from:
- **persona stream (true direction):** fresh seeded users from ``ml.data.simulator`` (the generator
  the app's demo import uses). Each row carries its real income/expense type, and the text is the
  ``merchant_raw`` the API categorises. Seeds never used for training data.
- **frozen final_test / val (gold-label direction, an upper bound):** none of the datasets record a
  direction. Gold Income -> credit and gold expense categories -> debit. Transfers / Investments /
  Others can be either, so those rows are scored both ways (``ambiguous as debit`` and
  ``ambiguous as credit``). Deriving direction from the label can only flatter the "after" numbers.

Usage: python -m ml.models.categorizer.eval_direction [--promote [--yes]]
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from ml.data.schema import CategoryMapper
from ml.data.simulator import Persona, iter_transactions
from ml.models.categorizer.direction import (
    CREDIT_LABELS,
    Direction,
    allowed_mask,
    as_direction,
    restrict_row,
)
from ml.models.categorizer.evaluation import compute_ece
from ml.models.categorizer.interface import ConfidenceBand, assign_confidence_band
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.output_guard import standard_guard
from sklearn.metrics import accuracy_score, f1_score

MODEL_PATH = Path("ml/artifacts/categorizer/model_a_v3.joblib")
FINAL_TEST = Path("ml/data/frozen/final_test.parquet")
VAL = Path("ml/data/processed/val_rebalanced.parquet")
REPORT_MD = Path("ml/reports/categorizer_direction_eval.md")
REPORT_JSON = Path("ml/reports/categorizer_direction_eval.json")
PERSONA_SEEDS = range(9_100_000, 9_100_010)  # 10 users per persona, never used for training
PERSONA_DAYS = 90
PERSONA_START = date(2026, 1, 1)
AMBIGUOUS = frozenset({"Transfers", "Investments", "Others"})


@dataclass(frozen=True)
class Rows:
    texts: list[str]
    labels: list[str]


def prob_matrix(
    model: TfidfCategorizer, texts: list[str], directions: Sequence[Direction | None]
) -> np.ndarray:
    """Full probability rows as the production path sees them: a rule hit is one-hot on the rule
    label (rules honour the direction), otherwise calibrated probabilities restricted by direction.
    """
    classes = [str(c) for c in model.classes_]
    idx = {c: i for i, c in enumerate(classes)}
    probs = model.predict_proba_calibrated(texts)
    out = np.zeros_like(probs)
    for i, text in enumerate(texts):
        hit = model.rules.match(text, directions[i]) if model.rules is not None else None
        if hit is not None and hit[0] in idx:
            out[i, idx[hit[0]]] = 1.0
        else:
            out[i] = restrict_row(probs[i], classes, directions[i]).probs
    return out


def scores(y_true: list[str], probs: np.ndarray, classes: list[str]) -> dict[str, float]:
    y_pred = [classes[i] for i in np.argmax(probs, axis=1)]
    return {
        "n": len(y_true),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "ece": float(compute_ece(y_true, probs, np.array(classes))),
    }


def gold_directions(labels: list[str], ambiguous_as: Direction) -> list[Direction]:
    return [
        (
            Direction.CREDIT
            if lbl == "Income"
            else (ambiguous_as if lbl in AMBIGUOUS else Direction.DEBIT)
        )
        for lbl in labels
    ]


def before_after(
    model: TfidfCategorizer, rows: Rows, dirs: list[Direction]
) -> dict[str, dict[str, float]]:
    classes = [str(c) for c in model.classes_]
    before = prob_matrix(model, rows.texts, [None] * len(rows.texts))
    after = prob_matrix(model, rows.texts, dirs)
    b, a = scores(rows.labels, before, classes), scores(rows.labels, after, classes)
    credit = np.array([d is Direction.CREDIT for d in dirs])
    out = {"before": b, "after": a}
    if credit.any():
        # Credits predicted as a label a credit can never have (the Money River symptom).
        not_credit = ~allowed_mask(classes, Direction.CREDIT)
        for name, m in (("before", before), ("after", after)):
            pred = np.argmax(m[credit], axis=1)
            out[name]["credits_as_expense_label"] = int(not_credit[pred].sum())
        out["before"]["credits"] = out["after"]["credits"] = int(credit.sum())
    return out


def persona_stream() -> tuple[Rows, list[Direction], dict[str, int]]:
    mapper = CategoryMapper.from_yaml()
    texts: list[str] = []
    labels: list[str] = []
    dirs: list[Direction] = []
    for persona in (Persona.STUDENT, Persona.SALARIED, Persona.FREELANCER):
        for seed in PERSONA_SEEDS:
            for t in iter_transactions(
                persona=persona, days=PERSONA_DAYS, start_date=PERSONA_START, seed=seed
            ):
                texts.append(t.merchant_raw or t.description)
                labels.append(mapper.map_category(t.category_hint))
                d = as_direction(t.txn_type)
                assert d is not None
                dirs.append(d)
    counts = {
        "rows": len(texts),
        "credits": sum(d is Direction.CREDIT for d in dirs),
        "users": 3 * len(PERSONA_SEEDS),
    }
    return Rows(texts, labels), dirs, counts


def review_effect(
    model: TfidfCategorizer, rows: Rows, dirs: Sequence[Direction | None]
) -> dict[str, float]:
    """Band shares and auto-apply precision (persona stream); no direction = shipped policy."""
    preds = model.predict_detailed(rows.texts, directions=list(dirs))
    bands = [
        assign_confidence_band(
            p.confidence, margin=p.margin, direction_conflict=p.direction_conflict
        )
        for p in preds
    ]
    auto = [i for i, b in enumerate(bands) if b is ConfidenceBand.AUTO_APPLY]
    return {
        "n": len(preds),
        "direction_conflicts": sum(p.direction_conflict for p in preds),
        "auto_share": len(auto) / len(preds),
        "auto_precision": (
            sum(preds[i].label == rows.labels[i] for i in auto) / len(auto) if auto else 0.0
        ),
        "review_share": sum(b is ConfidenceBand.REVIEW for b in bands) / len(preds),
        "suggest_share": sum(b is ConfidenceBand.SUGGEST_ONLY for b in bands) / len(preds),
    }


def frame_rows(df: pd.DataFrame) -> Rows:
    return Rows(df["description"].astype(str).tolist(), df["category"].astype(str).tolist())


def main(argv: list[str] | None = None) -> None:
    guard = standard_guard("categorizer_direction_eval", argv, __doc__ or "")
    model = TfidfCategorizer.load(MODEL_PATH)
    assert set(CREDIT_LABELS) <= {str(c) for c in model.classes_}

    results: dict[str, object] = {"model": str(MODEL_PATH)}

    rows, dirs, counts = persona_stream()
    results["persona_stream_true_direction"] = {
        "counts": counts,
        **before_after(model, rows, dirs),
        "review_policy_before": review_effect(model, rows, [None] * len(dirs)),
        "review_policy_after": review_effect(model, rows, dirs),
    }

    test = pd.read_parquet(FINAL_TEST)
    val = pd.read_parquet(VAL)
    slices = {
        "final_test india_like": test[test["is_india_like"].astype(bool)],
        "final_test india_like (non-simulator)": test[
            test["is_india_like"].astype(bool) & (test["source_dataset"] != "lumen_simulator")
        ],
        "final_test simulator": test[test["source_dataset"] == "lumen_simulator"],
        "val (calibration)": val,
        "val india_like": val[val["is_india_like"].astype(bool)],
    }
    for name, df in slices.items():
        r = frame_rows(df)
        results[name] = {
            f"ambiguous as {amb.value}": before_after(model, r, gold_directions(r.labels, amb))
            for amb in (Direction.DEBIT, Direction.CREDIT)
        }

    guard.log_params(model=str(MODEL_PATH), persona_seeds=f"{PERSONA_SEEDS.start}-{PERSONA_SEEDS.stop}")
    guard.log_data(MODEL_PATH, FINAL_TEST, VAL)
    guard.log_metrics(results)
    json_path = guard.path(REPORT_JSON)
    json_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    guard.path(REPORT_MD).write_text(render_markdown(results), encoding="utf-8")
    print(render_markdown(results))
    guard.finalize()


def _fmt(d: dict[str, float]) -> str:
    extra = (
        f" | {d['credits_as_expense_label']}/{d['credits']}"
        if "credits_as_expense_label" in d
        else ""
    )
    return f"{d['accuracy']:.4f} | {d['macro_f1']:.4f} | {d['ece']:.4f}{extra}"


def render_markdown(results: dict[str, object]) -> str:
    lines = [
        "# Categorizer: direction-aware labels, before/after",
        "",
        f"Model `{results['model']}` (unchanged artifact). Before = no direction (shipped "
        "behaviour); after = labels restricted by direction and renormalised, rules honour the "
        "direction. Accuracy | macro-F1 | ECE (10 bins) | credits predicted as an expense label.",
        "",
        "## Persona stream (true direction)",
        "",
    ]
    ps = results["persona_stream_true_direction"]
    assert isinstance(ps, dict)
    c = ps["counts"]
    lines += [
        f"{c['users']} fresh simulated users "
        f"(seeds {PERSONA_SEEDS.start}-{PERSONA_SEEDS.stop - 1}), {PERSONA_DAYS} days each: "
        f"{c['rows']} rows, {c['credits']} credits. Text = `merchant_raw`, as the API "
        "categorises it. Template-generated: indicative only.",
        "",
        "| | Accuracy | Macro-F1 | ECE | Credits as expense label |",
        "|---|---|---|---|---|",
        f"| Before | {_fmt(ps['before'])} |",
        f"| After | {_fmt(ps['after'])} |",
        "",
    ]
    lines += [
        "Review policy (thresholds v3.1; after: a direction conflict never auto-applies):",
        "",
        "| | Direction conflicts | Auto | Auto precision | Review | Suggest |",
        "|---|---|---|---|---|---|",
    ]
    for name in ("before", "after"):
        rp = ps[f"review_policy_{name}"]
        lines.append(
            f"| {name.capitalize()} | {rp['direction_conflicts']} | "
            f"{100 * rp['auto_share']:.1f}% | "
            f"{rp['auto_precision']:.4f} | {100 * rp['review_share']:.1f}% | "
            f"{100 * rp['suggest_share']:.1f}% |"
        )
    lines += [
        "",
        "## Frozen and validation data (direction from the gold label: an upper bound)",
        "",
        "Transfers / Investments / Others rows have no knowable direction; each table scores them "
        "as debits and again as credits.",
        "",
        "| Slice | Ambiguous rows as | n | Before (acc / F1 / ECE) | After (acc / F1 / ECE) |",
        "|---|---|---|---|---|",
    ]
    for name, v in results.items():
        if name in ("model", "persona_stream_true_direction") or not isinstance(v, dict):
            continue
        for amb, ba in v.items():
            b, a = ba["before"], ba["after"]
            lines.append(
                f"| {name} | {amb.split()[-1]} | {b['n']} | "
                f"{b['accuracy']:.4f} / {b['macro_f1']:.4f} / {b['ece']:.4f} | "
                f"{a['accuracy']:.4f} / {a['macro_f1']:.4f} / {a['ece']:.4f} |"
            )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
