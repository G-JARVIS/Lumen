"""MLflow tracking: every training/evaluation script declares what the run logs, and the guard
logs params, metrics, data hashes, the git commit and output artifacts."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from ml import tracking
from ml.output_guard import OutputGuard

REPO = Path(__file__).resolve().parents[2]

#: Active training / evaluation entry points. Each must log metrics through its OutputGuard.
TRACKED_SCRIPTS = (
    "ml/models/categorizer/train.py",
    "ml/models/categorizer/eval_v3.py",
    "ml/models/categorizer/eval_direction.py",
    "ml/models/categorizer/retrain.py",
    "ml/models/categorizer/finalize_v3.py",
    "ml/models/forecaster/evaluate.py",
    "ml/models/anomaly/evaluate.py",
    "ml/models/recurring/evaluate.py",
)


def _calls(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }


@pytest.mark.parametrize("script", TRACKED_SCRIPTS)
def test_training_and_eval_scripts_log_to_mlflow(script: str) -> None:
    calls = _calls(REPO / script)
    assert "log_metrics" in calls, f"{script} logs no metrics"
    assert "finalize" in calls, f"{script} never finalises its guard (no MLflow run)"


@pytest.mark.slow
def test_guard_logs_params_metrics_hashes_commit_and_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mlflow
    from mlflow import MlflowClient

    monkeypatch.setenv("LUMEN_MLFLOW", "on")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}")
    monkeypatch.setenv("MLFLOW_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    data = tmp_path / "input.csv"
    data.write_text("a,b\n1,2\n", encoding="utf-8")

    guard = OutputGuard("categorizer_unit", scratch_root=tmp_path / "scratch", repo_root=tmp_path)
    guard.log_params(seed=7)
    guard.log_data(data)
    guard.log_metrics({"macro_f1": 0.81, "per_class": {"Groceries": 0.7}, "note": "text"})
    guard.log_metrics({"rows": 12}, prefix="eval")
    guard.path("reports/out.md").write_text("# report\n", encoding="utf-8")
    guard.finalize()

    assert guard.mlflow_run_id is not None
    run = MlflowClient(tracking_uri=tracking.tracking_uri()).get_run(guard.mlflow_run_id)
    assert run.data.params["seed"] == "7"
    assert run.data.params["git_commit"] == tracking.git_commit()
    assert run.data.tags["mlflow.source.git.commit"] == tracking.git_commit()
    assert any(k.startswith("data_sha256.") for k in run.data.params)
    assert run.data.metrics == {"macro_f1": 0.81, "per_class.Groceries": 0.7, "eval.rows": 12.0}
    exp = mlflow.get_experiment(run.info.experiment_id)
    assert exp is not None and exp.name == "lumen-categorizer"
    files = {a.path for a in MlflowClient().list_artifacts(guard.mlflow_run_id, "reports")}
    assert files == {"reports/out.md"}


def test_tracking_off_logs_nothing(tmp_path: Path) -> None:
    guard = OutputGuard("categorizer_off", scratch_root=tmp_path, repo_root=tmp_path)
    guard.log_metrics({"x": 1})
    guard.finalize()
    assert guard.mlflow_run_id is None


def test_git_commit_is_read_without_a_git_binary(tmp_path: Path) -> None:
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git / "refs" / "heads" / "main").write_text("abc123\n", encoding="utf-8")
    assert tracking.git_commit(tmp_path) == "abc123"
    (git / "refs" / "heads" / "main").unlink()
    (git / "packed-refs").write_text("# pack\ndef456 refs/heads/main\n", encoding="utf-8")
    assert tracking.git_commit(tmp_path) == "def456"
