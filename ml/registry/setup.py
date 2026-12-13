"""Everything a fresh clone needs to serve the trained categoriser, in one command::

    docker compose run --rm trainer python -m ml.registry.setup

The model binary, the training data and the evaluation files are not in Git. This command downloads
the public datasets, builds the training data, trains the categoriser, registers it in MLflow as
``production``, and writes the manifest, the evaluation file Model Health reads and the held-out
rows the demo replays. The running API picks the model up by itself.

Steps whose result exists are skipped, so it is safe to repeat and never replaces a model.

``mitulshah/transaction-categorization`` needs an accepted licence and HF_TOKEN. Without it the
model is trained on the other sources: it works, but its scores differ from the published ones.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ml.data import replay
from ml.data.download import DEFAULT_RAW_DIR
from ml.registry import lifecycle

#: (--dataset name, file, needs an accepted licence)
DATASETS = (
    ("expense_tracker", "expense_tracker_002.parquet", False),
    ("arunagirinathan", "arunagirinathan_transaction_dataset.parquet", False),
    ("mitulshah", "mitulshah_transaction_categorization_100k.parquet", True),
)
PROCESSED = (
    *replay.TRAINING_FILES,
    lifecycle.TRAIN_PATH.with_name("test.parquet"),
    replay.HELDOUT_SPLITS["merchant_heldout"],
)


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def download_datasets(raw_dir: Path = DEFAULT_RAW_DIR) -> list[str]:
    """Download what is missing. Returns the datasets that could not be had."""
    from ml.data import download

    missing = []
    for name, filename, gated in DATASETS:
        if (raw_dir / filename).is_file():
            continue
        if gated and not os.environ.get("HF_TOKEN"):
            missing.append(name)
            continue
        try:
            download.main(["--dataset", name, "--output-dir", str(raw_dir)])
        except SystemExit:
            if not gated:
                raise
            missing.append(name)
    return missing


def build_training_data() -> None:
    from ml.data import build_dataset
    from ml.models.categorizer import prepare_data

    build_dataset.main([])
    prepare_data.main([])


def drop_sealed_test_rows() -> int:
    """Remove training rows that the committed sealed test also has.

    The split goes by row position, so leaving out a dataset moves other rows across it: some
    sealed test rows would be trained on, and the test score would be too good.
    """
    import pandas as pd

    sealed = {replay.text_key(str(d)) for d in pd.read_parquet(lifecycle.TEST_PATH)["description"]}
    dropped = 0
    for path in replay.TRAINING_FILES:
        rows = pd.read_parquet(path)
        keep = ~rows["description"].astype(str).map(replay.text_key).isin(sealed)
        dropped += int((~keep).sum())
        rows[keep].to_parquet(path, index=False)
    return dropped


def train_model(artifact: Path = lifecycle.BOOTSTRAP_ARTIFACT) -> None:
    """Fit the served model: the settings and seed of ``finalize_v3``."""
    from ml.models.categorizer.tfidf_model import TfidfCategorizer

    ds = lifecycle.load_datasets()
    model = TfidfCategorizer(
        classifier_type="svc", calibration_method="isotonic", use_rules=True, random_state=42
    )
    model.fit(ds.train_texts, ds.train_labels, val_texts=ds.val_texts, val_labels=ds.val_labels)
    artifact.parent.mkdir(parents=True, exist_ok=True)
    model.save(artifact)


def main() -> dict[str, Any]:
    seconds: dict[str, float] = {}

    def step(name: str, done: bool, run: Callable[[], Any]) -> Any:
        if done:
            _say(f"[setup] {name}: already there, skipped")
            return None
        _say(f"[setup] {name} ...")
        started = time.perf_counter()
        out = run()
        seconds[name] = round(time.perf_counter() - started, 1)
        return out

    manifest = lifecycle.Registry().read_manifest()
    have_model = manifest is not None or lifecycle.BOOTSTRAP_ARTIFACT.is_file()
    have_data = all(p.is_file() for p in PROCESSED)
    missing = step("download datasets", have_data, download_datasets) or []
    if missing:
        _say(
            f"[setup] NOTE: training without {', '.join(missing)} (needs an accepted licence and "
            "HF_TOKEN, see ml/data/DATA_CARD.md). Scores will differ from the published ones."
        )
    step("build training data", have_data, build_training_data)
    dropped = step("keep the sealed test sealed", not missing, drop_sealed_test_rows)
    step("train the categoriser", have_model, train_model)
    step("register it as production", manifest is not None, lifecycle.bootstrap)
    step("build the replay pool", replay.POOL_PATH.is_file(), replay.build_pool)

    manifest = lifecycle.Registry().read_manifest()
    assert manifest is not None
    evaluation = (
        lifecycle.MANIFEST_PATH.parent / "evaluations" / f"{manifest['registry_version']}.json"
    )
    if not evaluation.is_file():
        step("export the evaluation", False, lifecycle.export_evaluations)
    if seconds:
        from ml.registry.worker import tell_the_api

        tell_the_api()
    return {
        "model_version": manifest["model_version"],
        "registry_version": manifest["registry_version"],
        "artifact_sha256": manifest["artifact_sha256"],
        "artifact_bytes": manifest.get("artifact_bytes"),
        "val_macro_f1": manifest["metrics"].get("val_macro_f1"),
        "sealed_test_macro_f1": manifest["metrics"].get("sealed_test.macro_f1"),
        "evaluation": evaluation.name if evaluation.is_file() else None,
        "replay_rows": replay.load_manifest().get("rows"),
        "datasets_missing": missing,
        "training_rows_dropped": dropped or 0,
        "seconds": seconds,
    }


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
