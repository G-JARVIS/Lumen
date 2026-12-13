"""The fresh-clone setup command: what it skips, downloads and reports."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from ml.data import download, replay
from ml.registry import lifecycle, setup


def test_missing_public_datasets_are_downloaded_and_the_gated_one_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def _fake(argv: list[str]) -> int:
        asked.append(argv[1])
        return 0

    monkeypatch.setattr(download, "main", _fake)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    (tmp_path / "expense_tracker_002.parquet").touch()
    assert setup.download_datasets(tmp_path) == ["mitulshah"]
    assert asked == ["arunagirinathan"]

    monkeypatch.setenv("HF_TOKEN", "not-a-real-token")
    assert setup.download_datasets(tmp_path) == []
    assert asked[-1] == "mitulshah"


def test_a_failed_public_download_stops_the_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _refuse(argv: list[str]) -> int:
        raise SystemExit(1)

    monkeypatch.setattr(download, "main", _refuse)
    with pytest.raises(SystemExit):
        setup.download_datasets(tmp_path)


def test_rows_of_the_sealed_test_are_never_trained_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sealed, train = tmp_path / "final_test.parquet", tmp_path / "train.parquet"
    pd.DataFrame({"description": ["UPI/Blue Tokai"]}).to_parquet(sealed)
    pd.DataFrame({"description": ["upi/blue  tokai", "UPI/Swiggy"]}).to_parquet(train)
    monkeypatch.setattr(lifecycle, "TEST_PATH", sealed)
    monkeypatch.setattr(replay, "TRAINING_FILES", (train,))
    assert setup.drop_sealed_test_rows() == 1
    assert pd.read_parquet(train)["description"].tolist() == ["UPI/Swiggy"]


def test_an_existing_model_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _must_not_run(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a finished step ran again")

    manifest = {
        "model_version": "v3.0",
        "registry_version": "1",
        "artifact_sha256": "a" * 64,
        "metrics": {"val_macro_f1": 0.99},
    }
    (tmp_path / "evaluations").mkdir()
    for name in ("pool", "data", "evaluations/1.json"):
        (tmp_path / name).touch()

    class _Registry:
        def read_manifest(self) -> dict[str, object]:
            return manifest

    monkeypatch.setattr(lifecycle, "Registry", _Registry)
    monkeypatch.setattr(lifecycle, "MANIFEST_PATH", tmp_path / "production.manifest.json")
    monkeypatch.setattr(lifecycle, "bootstrap", _must_not_run)
    monkeypatch.setattr(setup, "PROCESSED", (tmp_path / "data",))
    monkeypatch.setattr(replay, "POOL_PATH", tmp_path / "pool")
    monkeypatch.setattr(replay, "load_manifest", lambda: {"rows": 5})
    for name in ("download_datasets", "build_training_data", "train_model"):
        monkeypatch.setattr(setup, name, _must_not_run)
    out = setup.main()
    assert out["seconds"] == {} and out["model_version"] == "v3.0"
    assert out["evaluation"] == "1.json"
