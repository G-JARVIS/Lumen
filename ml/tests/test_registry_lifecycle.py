"""Registry lifecycle on a temporary MLflow store: bootstrap, promotion, rejection, rollback,
manifest export and hash checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from ml.registry import gate_fixture
from ml.registry.gate_fixture import FEEDBACK, MERCHANTS
from ml.registry.lifecycle import (
    CANDIDATE,
    PRODUCTION,
    Datasets,
    ManifestError,
    Registry,
    bootstrap,
    export_evaluations,
    rollback,
    run_retrain,
)

pytestmark = pytest.mark.slow  # every test opens a real MLflow store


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
    data = gate_fixture.datasets()
    data.files = [train]
    return data


@pytest.fixture
def weak_artifact(tmp_path: Path) -> Path:
    return gate_fixture.save_weak_production(tmp_path / "weak.joblib")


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
    assert promoted["feedback_validation"]["p_value"] < 0.05
    run = registry.client.get_run(promoted["mlflow_run_id"])
    assert run.data.metrics["feedback_validation.p_value"] == pytest.approx(
        promoted["feedback_validation"]["p_value"]
    )
    assert registry.alias_version(PRODUCTION) == "2"
    assert registry.alias_version(CANDIDATE) == "2"
    m = _manifest(registry)
    assert (m["registry_version"], m["model_version"], m["previous_version"]) == ("2", "v-c1", "1")
    assert m["mlflow_run_id"] == promoted["mlflow_run_id"]

    # Same data again: nothing left to learn, so the candidate is registered but rejected.
    rejected = run_retrain(
        FEEDBACK, min_corrections=3, registry=registry, datasets=datasets, candidate_label="v-c2"
    )
    assert rejected["promoted"] is False
    assert rejected["reasons"] == ["no significant improvement on held-out feedback"]
    assert registry.alias_version(CANDIDATE) == "3"
    assert registry.alias_version(PRODUCTION) == "2"  # alias did not move
    assert _manifest(registry)["registry_version"] == "2"  # manifest untouched
    mv = registry.client.get_model_version(registry.model_name, "3")
    assert mv.tags["gate"] == "rejected"

    # Every registered version has its evaluation file, the rejected one too.
    files = {p.name: json.loads(p.read_text()) for p in registry.evaluations_dir.iterdir()}
    assert sorted(files) == ["1.json", "2.json", "3.json"]
    assert files["3.json"]["model_version"] == "v-c2"
    assert files["3.json"]["trained_at_basis"] == "training run"
    assert files["3.json"]["mlflow_run_id"] == rejected["mlflow_run_id"]
    assert files["2.json"]["splits"]["validation"]["rows"] == len(datasets.val_texts)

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
    # Model Health shows the history to every user: no merchant texts from the per-example detail.
    assert promoted["feedback_examples"]
    assert all("feedback_examples" not in h for h in history)


def test_insufficient_feedback_is_recorded_without_a_candidate(
    registry: Registry, datasets: Datasets, weak_artifact: Path
) -> None:
    bootstrap(artifact=weak_artifact, label="v-weak", registry=registry, datasets=datasets)
    four_merchants = [r for r in FEEDBACK if r.merchant_norm != MERCHANTS[0]]
    out = run_retrain(four_merchants, min_corrections=3, registry=registry, datasets=datasets)
    assert out["promoted"] is False and out["reasons"] == ["insufficient feedback"]
    assert out["registry_version"] is None and out["feedback_validation"] is None
    assert (len(out["eligible_merchants"]), out["min_merchants"]) == (4, 5)
    assert registry.alias_version(CANDIDATE) == "1" and registry.alias_version(PRODUCTION) == "1"
    last = json.loads(registry.history_path.read_text(encoding="utf-8").splitlines()[-1])
    assert last["reasons"] == ["insufficient feedback"]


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


def test_evaluations_can_be_rebuilt_and_a_failure_never_undoes_a_registration(
    registry: Registry, datasets: Datasets, weak_artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as broken:
        broken.setattr(Registry, "export_evaluation", lambda *_a: 1 / 0)
        bootstrap(artifact=weak_artifact, label="v", registry=registry, datasets=datasets)
    assert registry.alias_version(PRODUCTION) == "1"
    assert not registry.evaluations_dir.exists()

    before = registry.manifest_path.read_bytes()
    assert set(export_evaluations(registry=registry, datasets=datasets)) == {"1"}
    written = json.loads((registry.evaluations_dir / "1.json").read_text(encoding="utf-8"))
    # A bootstrapped model was trained outside MLflow: its file's time is all that is known.
    assert written["trained_at_basis"] == "model file"
    assert registry.manifest_path.read_bytes() == before


def test_rollback_without_history_is_refused(registry: Registry) -> None:
    with pytest.raises(ManifestError):
        rollback(registry=registry)
