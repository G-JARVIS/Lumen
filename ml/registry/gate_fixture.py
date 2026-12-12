"""FIXTURE: a controlled retrain that demonstrates the promote path (ADR-0016).

    docker compose exec trainer python -m ml.registry.gate_fixture

Everything here is made up: a tiny synthetic base dataset, five fictional merchants, and a
"production" model deliberately trained to mislabel them. Its numbers say nothing about the real
model. It shows that the gate, the registry aliases, the manifest export and the rollback work when
a candidate does learn from corrections, followed by the two rejections.

It runs against a temporary MLflow store and manifest; the real registry, history and production
model are never opened.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ml.models.categorizer.feedback_rule import FeedbackRecord
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.registry.lifecycle import Datasets, Registry, bootstrap, rollback, run_retrain

#: Fictional merchants; the fixture's production model has learned they are Transport.
MERCHANTS = ("kaveri tiffin", "malgudi mess", "udupi sagar", "annapurna bhojan", "rayar kadai")
TRUE_LABEL = "Food & Dining"

#: Four corrections per merchant, each with its own text and transaction.
FEEDBACK = [
    FeedbackRecord("fixture", m, f"UPI/{i}/{m} outlet {i}", TRUE_LABEL, txn_id=f"{m}-{i}")
    for m in MERCHANTS
    for i in range(4)
]


def datasets() -> Datasets:
    train = {
        "swiggy food order": "Food & Dining",
        "zomato dinner": "Food & Dining",
        "blinkit grocery": "Groceries",
        "zepto vegetables": "Groceries",
        "uber cab ride": "Transport",
        "ola auto trip": "Transport",
        "netflix monthly": "Entertainment",
        "spotify subscription": "Entertainment",
    }
    val = {
        "swiggy lunch": "Food & Dining",
        "blinkit milk": "Groceries",
        "uber airport": "Transport",
        "netflix plan": "Entertainment",
    }
    test = {
        "swiggy biryani": "Food & Dining",
        "zepto fruits": "Groceries",
        "ola ride": "Transport",
        "spotify premium": "Entertainment",
    }
    return Datasets(
        train_texts=list(train) * 3,
        train_labels=list(train.values()) * 3,
        val_texts=list(val) * 6,
        val_labels=list(val.values()) * 6,
        test_texts=list(test),
        test_labels=list(test.values()),
    )


def save_weak_production(path: Path) -> Path:
    """A weak model that calls every fixture merchant Transport."""
    weak = TfidfCategorizer(classifier_type="lr", use_rules=False, random_state=42)
    weak.fit(
        ["blinkit grocery", "uber cab", "netflix sub", "swiggy food", *MERCHANTS] * 3,
        ["Groceries", "Transport", "Entertainment", "Food & Dining", *["Transport"] * 5] * 3,
    )
    weak.save(path)
    return path


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="lumen-gate-fixture-", ignore_cleanup_errors=True) as d:
        work = Path(d)
        os.environ["LUMEN_MLFLOW"] = "on"
        os.environ["MLFLOW_TRACKING_URI"] = f"sqlite:///{(work / 'mlflow.db').as_posix()}"
        os.environ["MLFLOW_ARTIFACT_ROOT"] = str(work / "artifacts")
        reg = Registry(
            manifest_path=work / "production.manifest.json",
            history_path=work / "history.jsonl",
            repo_root=work,
        )
        ds = datasets()
        bootstrap(
            artifact=save_weak_production(work / "weak.joblib"),
            label="fixture-weak",
            registry=reg,
            datasets=ds,
        )

        def _run(name: str, feedback: list[FeedbackRecord]) -> dict[str, Any]:
            out = run_retrain(
                feedback,
                min_corrections=3,
                registry=reg,
                datasets=ds,
                candidate_label=f"fixture-{name}",
                requested_by="fixture",
            )
            keys = ("promoted", "reasons", "production_version_before", "production_version")
            return {
                "run": name,
                **{k: out[k] for k in keys},
                "feedback_validation": out["feedback_validation"],
                "global_validation": out["metrics"],
            }

        runs = [
            _run("learnable-corrections", FEEDBACK),
            _run("same-corrections-again", FEEDBACK),
            _run("four-merchants-only", [r for r in FEEDBACK if r.merchant_norm != MERCHANTS[0]]),
        ]
        back = rollback(registry=reg)
        report = {
            "FIXTURE": "synthetic data in a temporary registry; not a result about the real model",
            "runs": runs,
            "rollback": {"production_version": back["registry_version"]},
        }
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
