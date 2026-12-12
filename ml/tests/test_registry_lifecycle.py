"""Registry lifecycle on a temporary MLflow store: bootstrap, promotion, rejection, rollback,
manifest export and hash checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from ml.models.categorizer.retrain import FeedbackRecord
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.registry.lifecycle import (
    CANDIDATE,
    PRODUCTION,
    Datasets,
    ManifestError,
    Registry,
    bootstrap,
    rollback,
    run_retrain,
)


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.setenv("LUMEN_MLFLOW", "on")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}")
    monkeypatch.setenv("MLFLOW_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    thresholds = tmp_path / "thresholds.yaml"
    thresholds.write_text("auto_apply: 0.9\nreview: 0.6\n", encoding="utf-8")
    return Registry(
        manifest_path=tmp_path / "production.manifest.json",
        history_path=tmp_path / "history.jsonl",
        thresholds_path=thresholds,
        repo_root=tmp_path,
    )


@pytest.fixture
def datasets(tmp_path: Path) -> Datasets:
    train = tmp_path / "train.txt"
    train.write_text("synthetic", encoding="utf-8")
    return Datasets(
        train_texts=[
            "swiggy food order",
            "zomato dinner",
            "blinkit grocery",
            "zepto vegetables",
            "uber cab ride",
            "ola auto trip",
            "netflix monthly",
            "spotify subscription",
        ]
        * 3,
        train_labels=[
            "Food & Dining",
            "Food & Dining",
            "Groceries",
            "Groceries",
            "Transport",
            "Transport",
            "Entertainment",
            "Entertainment",
        ]
        * 3,
        val_texts=[
            "swiggy lunch",
            "blinkit milk",
            "uber airport",
            "netflix plan",
            "customteaartisan shop",
        ]
        * 6,
        val_labels=["Food & Dining", "Groceries", "Transport", "Entertainment", "Food & Dining"]
        * 6,
        test_texts=["swiggy biryani", "zepto fruits", "ola ride", "spotify premium"],
        test_labels=["Food & Dining", "Groceries", "Transport", "Entertainment"],
        files=[train],
    )


@pytest.fixture
def weak_artifact(tmp_path: Path) -> Path:
    weak = TfidfCategorizer(classifier_type="lr", use_rules=False, random_state=42)
    weak.fit(
        ["blinkit grocery", "uber cab", "netflix sub", "customteaartisan shop"] * 3,
        ["Groceries", "Transport", "Entertainment", "Transport"] * 3,
    )
    path = tmp_path / "weak.joblib"
    weak.save(path)
    return path


FEEDBACK = [
    FeedbackRecord("demo", "customteaartisan", "customteaartisan shop", "Food & Dining")
    for _ in range(3)
]


def _manifest(reg: Registry) -> dict[str, object]:
    return json.loads(reg.manifest_path.read_text(encoding="utf-8"))


def test_bootstrap_registers_production_and_exports_a_verified_manifest(
    registry: Registry, datasets: Datasets, weak_artifact: Path
) -> None:
    out = bootstrap(artifact=weak_artifact, label="v-weak", registry=registry, datasets=datasets)
    assert out["registry_version"] == "1"
    assert registry.alias_version(PRODUCTION) == "1"
    assert registry.alias_version(CANDIDATE) == "1"
    m = _manifest(registry)
    assert m["model_version"] == "v-weak" and m["registry_version"] == "1"
    assert m["previous_version"] is None
    assert m["thresholds"]["values"] == {"auto_apply": 0.9, "review": 0.6}  # type: ignore[index]
    assert {Path(k).name for k in m["data_hashes"]} == {"train.txt", "weak.joblib"}  # type: ignore[union-attr]
    assert "val_macro_f1" in m["metrics"]  # type: ignore[operator]
    assert registry.production_artifact() == registry.repo_root / str(m["artifact_path"])
    # The run carries the git commit and data hashes.
    run = registry.client.get_run(str(m["mlflow_run_id"]))
    assert "git_commit" in run.data.params
    assert any(k.startswith("data_sha256.") for k in run.data.params)


def test_gate_promotes_a_better_candidate_then_rejects_an_equal_one_then_rolls_back(
    registry: Registry, datasets: Datasets, weak_artifact: Path
) -> None:
    bootstrap(artifact=weak_artifact, label="v-weak", registry=registry, datasets=datasets)

    promoted = run_retrain(
        FEEDBACK, min_corrections=3, registry=registry, datasets=datasets, candidate_label="v-c1"
    )
    assert promoted["promoted"] is True and promoted["reasons"] == []
    assert promoted["metrics"]["delta_macro_f1"] > promoted["metrics"]["bootstrap_noise_se"]
    assert registry.alias_version(PRODUCTION) == "2"
    assert registry.alias_version(CANDIDATE) == "2"
    m = _manifest(registry)
    assert (m["registry_version"], m["model_version"], m["previous_version"]) == ("2", "v-c1", "1")
    assert m["mlflow_run_id"] == promoted["mlflow_run_id"]

    # Same data again: no gain over production, so the candidate is registered but rejected.
    rejected = run_retrain(
        FEEDBACK, min_corrections=3, registry=registry, datasets=datasets, candidate_label="v-c2"
    )
    assert rejected["promoted"] is False
    assert "val macro-F1 gain not above bootstrap noise" in rejected["reasons"]
    assert registry.alias_version(CANDIDATE) == "3"
    assert registry.alias_version(PRODUCTION) == "2"  # alias did not move
    assert _manifest(registry)["registry_version"] == "2"  # manifest untouched
    mv = registry.client.get_model_version(registry.model_name, "3")
    assert mv.tags["gate"] == "rejected"

    # Rollback: production returns to the previous version and the manifest follows.
    rolled = rollback(registry=registry)
    assert rolled["registry_version"] == "1" and rolled["previous_version"] == "2"
    assert registry.alias_version(PRODUCTION) == "1"

    history = [
        json.loads(line) for line in registry.history_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [(h["event"], h["promoted"]) for h in history] == [
        ("bootstrap", True),
        ("retrain", True),
        ("retrain", False),
        ("rollback", True),
    ]


def test_below_k_corrections_trains_on_base_data_only(
    registry: Registry, datasets: Datasets, weak_artifact: Path
) -> None:
    bootstrap(artifact=weak_artifact, label="v-weak", registry=registry, datasets=datasets)
    out = run_retrain(
        FEEDBACK[:2], min_corrections=3, registry=registry, datasets=datasets, candidate_label="v-k"
    )
    assert out["eligible_merchants"] == {}
    assert out["metrics"]["validated_feedback_rows"] == 0
    run = registry.client.get_run(out["mlflow_run_id"])
    assert run.data.params["min_corrections"] == "3"


def test_hash_mismatch_refuses_to_export_or_serve(
    registry: Registry, datasets: Datasets, weak_artifact: Path
) -> None:
    bootstrap(artifact=weak_artifact, label="v-weak", registry=registry, datasets=datasets)
    served = registry.production_artifact()
    assert served is not None
    served.write_bytes(served.read_bytes() + b"tampered")
    with pytest.raises(ManifestError):
        registry.production_artifact()
    with pytest.raises(ManifestError):
        registry.export_manifest("1", previous_version=None)
    with pytest.raises(ManifestError):  # retraining refuses to gate against a tampered model
        run_retrain(FEEDBACK, min_corrections=3, registry=registry, datasets=datasets)


def test_rollback_without_history_is_refused(registry: Registry) -> None:
    with pytest.raises(ManifestError):
        rollback(registry=registry)
