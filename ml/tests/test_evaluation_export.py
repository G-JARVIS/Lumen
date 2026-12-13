"""The evaluation file of a categoriser version, and the manifests of the other models."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from ml import output_guard as og
from ml.models.categorizer.tfidf_model import TfidfCategorizer
from ml.registry import gate_fixture
from ml.registry.component_manifest import build_component_manifest, text_sha256
from ml.registry.evaluation_export import BANDS, build_evaluation, histogram, score_rows

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def model() -> TfidfCategorizer:
    data = gate_fixture.datasets()
    return TfidfCategorizer(classifier_type="svc", use_rules=False, random_state=42).fit(
        data.train_texts, data.train_labels, data.val_texts, data.val_labels
    )


def test_stored_predictions_decode_to_what_the_model_predicts(model: TfidfCategorizer) -> None:
    data = gate_fixture.datasets()
    out = build_evaluation(
        model,
        splits={"validation": (data.val_texts, data.val_labels)},
        train_texts=data.train_texts,
        train_amounts_minor=[None] * 4 + [100 * (i + 1) for i in range(len(data.train_texts) - 4)],
    )
    split, labels = out["splits"]["validation"], out["labels"]
    scored = score_rows(model, data.val_texts)
    assert [labels[i] for i in split["true"]] == data.val_labels
    assert [labels[i] for i in split["predicted"]] == scored.labels
    assert [BANDS[i] for i in split["band"]] == scored.bands
    assert all(0 <= c <= 10_000 for c in split["confidence_bp"])
    # Texts stay in the training environment.
    assert not any(text in json.dumps(out) for text in data.val_texts + data.train_texts)


def test_reference_counts_only_rows_with_an_amount_and_bands_add_up(
    model: TfidfCategorizer,
) -> None:
    data = gate_fixture.datasets()
    n = len(data.train_texts)
    ref = build_evaluation(
        model,
        splits={"validation": (data.val_texts, data.val_labels)},
        train_texts=data.train_texts,
        train_amounts_minor=[None] * 4 + [100 * (i + 1) for i in range(n - 4)],
    )["reference"]
    assert (ref["rows"], ref["rows_without_amount_left_out"]) == (n - 4, 4)
    for feature, counts in ref["counts"]["all"].items():
        assert sum(counts) == n - 4
        assert [sum(c) for c in zip(*(ref["counts"][b][feature] for b in BANDS), strict=True)] == (
            counts
        )


def test_histogram_bins_include_their_lower_edge() -> None:
    assert histogram([0, 9.99, 10, 19, 20, 500], [10, 20]) == [2, 2, 2]


def test_component_manifest_records_code_config_metrics_and_run_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (repo / "ml/config").mkdir(parents=True)
    (repo / "ml/detector.py").write_bytes(b"x = 1\r\n")
    (repo / "ml/config/t.yaml").write_bytes(b"version: '1.0'\r\n")
    manifest = build_component_manifest(
        component="recurring",
        model_version="regularity-1.0",
        training="rules",
        sources=["ml/detector.py"],
        thresholds_path="ml/config/t.yaml",
        metrics={"precision": 1.0, "by_type": {"a": 0.5}},
        metrics_note="made up for this test",
        repo_root=repo,
    )
    (repo / "unix.py").write_bytes(b"x = 1\n")
    assert manifest["source_sha256"] == {"ml/detector.py": text_sha256(repo / "unix.py")}
    assert manifest["thresholds"]["values"] == {"version": "1.0"}
    assert manifest["metrics"] == {"by_type.a": 0.5, "precision": 1.0}

    guard = og.OutputGuard(
        "run", promote=True, assume_yes=True, scratch_root=tmp_path / "s", repo_root=repo
    )
    target = repo / "ml/artifacts/recurring/production.manifest.json"
    guard.write_manifest(target, manifest)
    monkeypatch.setattr(guard, "_track", lambda _written: setattr(guard, "mlflow_run_id", "run-7"))
    guard.finalize()
    assert json.loads(target.read_text(encoding="utf-8"))["mlflow_run_id"] == "run-7"


@pytest.mark.parametrize(
    ("component", "config"),
    [
        ("forecaster", None),
        ("anomaly", "anomaly_thresholds"),
        ("recurring", "recurring_thresholds"),
    ],
)
def test_committed_manifests_describe_the_committed_code(
    component: str, config: str | None
) -> None:
    """When this fails: re-run ``python -m ml.models.<component>.evaluate --promote`` so the
    published metrics belong to the code that runs."""
    manifest = json.loads(
        (REPO / f"ml/artifacts/{component}/production.manifest.json").read_text(encoding="utf-8")
    )
    for source, sha in manifest["source_sha256"].items():
        assert text_sha256(REPO / source) == sha, f"{source} changed since it was evaluated"
    if config is not None:
        values = yaml.safe_load((REPO / f"ml/config/{config}.yaml").read_text(encoding="utf-8"))
        assert manifest["thresholds"]["values"] == values
