"""Evaluation / training scripts never overwrite committed configs or model artifacts."""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path

import ml.output_guard as og
import pytest
import yaml
from ml.models.anomaly import evaluate as anomaly_eval

REPO = Path(__file__).resolve().parents[2]
COMMITTED = [
    REPO / "ml/config/anomaly_thresholds.yaml",
    REPO / "ml/artifacts/anomaly/iforest_v1.joblib",
    REPO / "ml/reports/anomaly_comparison.md",
]
_TINY = [
    "--train-users-per-persona", "1",
    "--val-users-per-persona", "1",
    "--test-users-per-persona", "1",
    "--bootstrap", "5",
    "--skip-creditcard",
]  # fmt: skip


def _digests() -> dict[Path, str]:
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in COMMITTED}


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(og, "SCRATCH_ROOT", tmp_path / "_scratch")
    return tmp_path / "_scratch"


@pytest.mark.artifacts
@pytest.mark.parametrize("retune", [False, True])
def test_anomaly_evaluation_leaves_committed_files_byte_identical(
    scratch: Path, retune: bool
) -> None:
    before = _digests()
    result = anomaly_eval.main([*_TINY, *(["--retune"] if retune else [])])
    assert _digests() == before  # thresholds yaml, iforest joblib and report untouched

    run_dir = scratch / "anomaly_eval"
    assert result["run_dir"] == run_dir
    assert (run_dir / "ml/reports/anomaly_comparison.md").is_file()
    if retune:  # re-tuned outputs exist only in scratch, with every committed key preserved
        tuned = yaml.safe_load((run_dir / "ml/config/anomaly_thresholds.yaml").read_text())
        committed = yaml.safe_load(COMMITTED[0].read_text())
        assert set(tuned) == set(committed)
        assert (run_dir / "ml/artifacts/anomaly/iforest_v1.joblib").is_file()
    else:  # default mode evaluates with the committed thresholds
        assert result["config"].zscore_threshold == 11.23


@pytest.mark.artifacts
def test_promote_shows_config_diff_and_declining_keeps_committed_files(
    scratch: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _digests()
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    result = anomaly_eval.main([*_TINY, "--retune", "--promote"])
    out = capsys.readouterr().out
    assert "~ zscore_threshold: 11.23 ->" in out
    assert "Promotion cancelled; committed files untouched." in out
    assert result["promoted"] == []
    assert _digests() == before


def test_output_guard_promotes_only_on_confirmation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    committed = repo / "ml/config/x.yaml"
    committed.parent.mkdir(parents=True)
    committed.write_text("a: 1\nb: keep\n", encoding="utf-8")

    for answer, expected in (("n", "a: 1\nb: keep\n"), ("y", "a: 2\nb: keep\nc: new\n")):
        guard = og.OutputGuard(
            "run",
            promote=True,
            input_fn=lambda _p, a=answer: a,
            scratch_root=tmp_path / "s",
            repo_root=repo,
        )
        guard.path(committed).write_text("a: 2\nb: keep\nc: new\n", encoding="utf-8")
        guard.finalize()
        assert committed.read_text(encoding="utf-8") == expected

    assert og.config_value_diff({"a": 1, "b": {"x": 1}}, {"a": 2, "b": {"y": 1}}) == [
        "  ~ a: 1 -> 2",
        "  - b.x: 1 (removed)",
        "  + b.y: 1 (added)",
    ]


def test_output_guard_without_promote_never_touches_committed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    committed = repo / "ml/artifacts/m.joblib"
    committed.parent.mkdir(parents=True)
    committed.write_bytes(b"original")
    guard = og.OutputGuard("run", scratch_root=tmp_path / "s", repo_root=repo)
    out = guard.path(committed)
    out.write_bytes(b"new model")
    assert guard.finalize() == []
    assert committed.read_bytes() == b"original"
    assert out == tmp_path / "s/run/ml/artifacts/m.joblib"


# Modules that write files must route them through ml.output_guard. Exempt: library save()
# helpers that only write to a caller-supplied path, the guard itself, raw-data downloaders that
# write only to git-ignored ml/data/raw|processed, the replay-pool builder (git-ignored
# ml/data/replay), the registry lifecycle (git-ignored manifest/history and the MLflow store,
# never committed files), the gate fixture (a temporary directory only), and the git-ignored
# own-data evaluation.
_EXEMPT = {
    "ml/output_guard.py",
    "ml/models/anomaly/isolation_forest.py",
    "ml/models/categorizer/tfidf_model.py",
    "ml/models/categorizer/embedding_model.py",
    "ml/data/download.py",
    "ml/data/split.py",
    "ml/data/replay.py",
    "ml/registry/lifecycle.py",
    "ml/registry/gate_fixture.py",
    "ml/registry/setup.py",  # git-ignored ml/data/processed and *.joblib only
    "ml/models/categorizer/eval_own.py",
}
_WRITE_CALLS = {"write_text", "write_bytes", "safe_dump", "to_parquet", "to_csv", "save", "dump"}


def _writes_files(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and (node.func.attr in _WRITE_CALLS or node.func.attr == "log_artifact")
        ):
            return True
    return False


def test_every_ml_script_that_writes_files_uses_the_output_guard() -> None:
    offenders = []
    for path in sorted((REPO / "ml").rglob("*.py")):
        rel = path.relative_to(REPO).as_posix()
        if (
            rel.startswith(("ml/.venv/", "ml/build/", "ml/tests/", "ml/notebooks/"))
            or rel in _EXEMPT
        ):
            continue
        source = path.read_text(encoding="utf-8")
        if _writes_files(ast.parse(source)) and "ml.output_guard" not in source:
            offenders.append(rel)
    assert offenders == [], f"write outputs via ml.output_guard: {offenders}"
