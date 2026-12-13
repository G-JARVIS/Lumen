"""Categoriser lifecycle on the MLflow model registry, exported as a manifest for the API.

* Every model is a registered version of ``lumen-categorizer``; its run logs params, metrics,
  data hashes, the git commit and the joblib artifact.
* Aliases: ``candidate`` is the latest trained model; ``production`` is what the API serves.
* The retrain gate (``ml/models/categorizer/retrain.py``) moves ``production`` only when the
  candidate is significantly better on held-out corrections and does not regress on the global
  validation set. Too few corrected merchants: nothing is trained or registered.
* Whenever ``production`` moves (promotion, bootstrap, rollback) a manifest is written to
  ``ml/artifacts/categorizer/production.manifest.json``: registry version, artifact path and
  SHA-256, metrics, thresholds and data hashes. The API loads the model from the manifest and
  checks the hash; it never talks to MLflow.
* Every registered version also gets ``evaluations/<version>.json``: its stored predictions and the
  training reference, for the API's Model Health (``ml/registry/evaluation_export.py``).

CLI (run where the MLflow store lives, e.g. ``docker compose run --rm trainer ...``)::

    python -m ml.registry.lifecycle bootstrap       # register v3 as production
    python -m ml.registry.lifecycle status
    python -m ml.registry.lifecycle rollback [--to N]
    python -m ml.registry.lifecycle export-evaluations   # (re)write every evaluation file
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

import yaml

from ml import tracking
from ml.data.replay import ReplayRow, normalise_merchant, row_key_for

REPO_ROOT = tracking.REPO_ROOT
MODEL_NAME = "lumen-categorizer"
PRODUCTION = "production"
CANDIDATE = "candidate"
EXPERIMENT = "lumen-categorizer"

MANIFEST_PATH = REPO_ROOT / "ml/artifacts/categorizer/production.manifest.json"
HISTORY_PATH = REPO_ROOT / "ml/artifacts/categorizer/retrain_history.jsonl"
THRESHOLDS_PATH = REPO_ROOT / "ml/config/categorizer_thresholds.yaml"
BOOTSTRAP_ARTIFACT = REPO_ROOT / "ml/artifacts/categorizer/model_a_v3.joblib"
TRAIN_PATH = REPO_ROOT / "ml/data/processed/train_rebalanced.parquet"
VAL_PATH = REPO_ROOT / "ml/data/processed/val_rebalanced.parquet"
TEST_PATH = REPO_ROOT / "ml/data/frozen/final_test.parquet"
MAPPING_PATH = REPO_ROOT / "ml/config/mapping.yaml"

MANIFEST_SCHEMA = 1

logger = logging.getLogger("lumen.registry")


def _uri_to_path(uri: str) -> Path:
    parsed = urlparse(uri)
    if parsed.scheme in ("", "file"):
        raw = url2pathname(unquote(parsed.path)) if parsed.scheme == "file" else uri
        if os.name == "nt" and raw.startswith("\\") and len(raw) > 2 and raw[2] == ":":
            raw = raw[1:]
        return Path(raw)
    raise ValueError(f"Only local artifact stores are supported, got {uri!r}")


def _atomic_write_json(path: Path, payload: dict[str, Any], *, indent: int | None = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        separators = None if indent else (",", ":")
        text = json.dumps(payload, indent=indent, sort_keys=True, separators=separators)
        fh.write(text + "\n")
    os.replace(tmp, path)


@dataclass(slots=True)
class Datasets:
    """Texts and labels for gating, plus the files they came from (hashed into the run)."""

    train_texts: list[str]
    train_labels: list[str]
    val_texts: list[str]
    val_labels: list[str]
    test_texts: list[str] | None = None
    test_labels: list[str] | None = None
    #: Training rows that look like real narrations, for the drift reference. Never trained on
    #: separately: they are part of ``train_texts``.
    reference_pool: list[ReplayRow] | None = None
    files: list[Path] = field(default_factory=list)


def reference_rows(train: Any) -> list[ReplayRow]:
    """Training rows with an amount: the others are bare merchant names, not bank narrations."""
    return [
        ReplayRow(
            row_key=row_key_for("train", str(r.description)),
            split="train",
            source_dataset=str(r.source_dataset),
            description=str(r.description),
            merchant_norm=normalise_merchant(str(r.merchant_norm)),
            true_label=str(r.category),
        )
        for r in train[train["amount_minor"].notna()].itertuples(index=False)
    ]


def load_datasets() -> Datasets:
    import pandas as pd

    from ml.models.categorizer.prepare_data import apply_mapping_conventions

    mapping_cfg = yaml.safe_load(MAPPING_PATH.read_text(encoding="utf-8"))

    def _load(path: Path) -> tuple[list[str], list[str], pd.DataFrame]:
        df = apply_mapping_conventions(pd.read_parquet(path), mapping_cfg)
        return df["description"].astype(str).tolist(), df["category"].astype(str).tolist(), df

    tr, va, te = _load(TRAIN_PATH), _load(VAL_PATH), _load(TEST_PATH)
    return Datasets(
        train_texts=tr[0],
        train_labels=tr[1],
        val_texts=va[0],
        val_labels=va[1],
        test_texts=te[0],
        test_labels=te[1],
        reference_pool=reference_rows(tr[2]),
        files=[TRAIN_PATH, VAL_PATH, TEST_PATH, MAPPING_PATH],
    )


class ManifestError(RuntimeError):
    pass


class Registry:
    """The categoriser's MLflow registry entry plus its exported manifest and history."""

    def __init__(
        self,
        *,
        model_name: str = MODEL_NAME,
        manifest_path: Path = MANIFEST_PATH,
        history_path: Path = HISTORY_PATH,
        thresholds_path: Path = THRESHOLDS_PATH,
        repo_root: Path = REPO_ROOT,
    ) -> None:
        from mlflow import MlflowClient

        self.model_name = model_name
        self.manifest_path = manifest_path
        self.evaluations_dir = manifest_path.parent / "evaluations"
        self.history_path = history_path
        self.thresholds_path = thresholds_path
        self.repo_root = repo_root
        self.client = MlflowClient(tracking_uri=tracking.tracking_uri())

    # --- registry ---------------------------------------------------------------------------

    def alias_version(self, alias: str) -> str | None:
        from mlflow.exceptions import MlflowException

        try:
            return str(self.client.get_model_version_by_alias(self.model_name, alias).version)
        except MlflowException:
            return None

    def register(
        self,
        artifact: Path,
        *,
        label: str,
        run_name: str,
        params: dict[str, Any],
        metrics: dict[str, Any],
        data: Sequence[Path],
        tags: dict[str, str] | None = None,
    ) -> tuple[str, str]:
        """Log a run with the artifact and register it as a new version. Returns (version, run)."""
        from mlflow.exceptions import MlflowException

        import mlflow

        sha = tracking.file_sha256(artifact)
        with tracking.start_run(
            run_name,
            experiment=EXPERIMENT,
            params={"model_label": label, **params},
            data=data,
            tags={"lumen.model_label": label, **(tags or {})},
        ) as run:
            tracking.log_metrics(metrics)
            mlflow.log_artifact(str(artifact), artifact_path="model")
            if self.thresholds_path.is_file():
                mlflow.log_artifact(str(self.thresholds_path), artifact_path="config")
            run_id = str(run.info.run_id)
            source = f"{run.info.artifact_uri}/model/{artifact.name}"
        try:
            self.client.get_registered_model(self.model_name)
        except MlflowException:
            self.client.create_registered_model(
                self.model_name, description="Lumen transaction categoriser (TF-IDF + LinearSVC)."
            )
        import sklearn

        mv = self.client.create_model_version(
            self.model_name,
            source=source,
            run_id=run_id,
            tags={
                "model_label": label,
                "artifact_sha256": sha,
                "sklearn_version": sklearn.__version__,
                **(tags or {}),
            },
        )
        return str(mv.version), run_id

    def artifact_path(self, version: str) -> Path:
        mv = self.client.get_model_version(self.model_name, version)
        return _uri_to_path(str(mv.source))

    def set_alias(self, alias: str, version: str) -> None:
        self.client.set_registered_model_alias(self.model_name, alias, version)

    # --- manifest ---------------------------------------------------------------------------

    def export_manifest(self, version: str, *, previous_version: str | None) -> dict[str, Any]:
        mv = self.client.get_model_version(self.model_name, version)
        run = self.client.get_run(str(mv.run_id))
        artifact = _uri_to_path(str(mv.source))
        sha = tracking.file_sha256(artifact)
        if sha != mv.tags.get("artifact_sha256"):
            raise ManifestError(
                f"version {version}: artifact hash {sha[:12]} does not match the registered "
                f"{str(mv.tags.get('artifact_sha256'))[:12]}"
            )
        thresholds: dict[str, Any] = {}
        if self.thresholds_path.is_file():
            thresholds = {
                "path": tracking.rel(self.thresholds_path, self.repo_root),
                "sha256": tracking.file_sha256(self.thresholds_path),
                "values": yaml.safe_load(self.thresholds_path.read_text(encoding="utf-8")),
            }
        hashes_file = _uri_to_path(str(run.info.artifact_uri)) / "data_hashes.json"
        data_hashes: dict[str, str] = (
            json.loads(hashes_file.read_text(encoding="utf-8")) if hashes_file.is_file() else {}
        )
        manifest: dict[str, Any] = {
            "schema": MANIFEST_SCHEMA,
            "model_name": self.model_name,
            "alias": PRODUCTION,
            "registry_version": str(version),
            "model_version": str(mv.tags.get("model_label", f"r{version}")),
            "artifact_path": tracking.rel(artifact, self.repo_root),
            "artifact_sha256": sha,
            "artifact_bytes": artifact.stat().st_size,
            "sklearn_version": mv.tags.get("sklearn_version"),
            "metrics": dict(sorted(run.data.metrics.items())),
            "thresholds": thresholds,
            "data_hashes": dict(sorted(data_hashes.items())),
            "mlflow_run_id": str(mv.run_id),
            "git_commit": run.data.tags.get("mlflow.source.git.commit", "unknown"),
            "previous_version": previous_version,
            "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        _atomic_write_json(self.manifest_path, manifest)
        return manifest

    def read_manifest(self) -> dict[str, Any] | None:
        if not self.manifest_path.is_file():
            return None
        loaded: dict[str, Any] = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        return loaded

    def production_artifact(self) -> Path | None:
        """The served model's artifact, verified against the manifest hash."""
        manifest = self.read_manifest()
        if manifest is None:
            return None
        path: Path = self.repo_root / str(manifest["artifact_path"])
        if not path.is_file() or tracking.file_sha256(path) != manifest["artifact_sha256"]:
            raise ManifestError(f"production artifact {path} is missing or its hash changed")
        return path

    def move_production(self, version: str, *, reason: str) -> dict[str, Any]:
        previous = self.alias_version(PRODUCTION)
        manifest = self.export_manifest(version, previous_version=previous)
        self.set_alias(PRODUCTION, version)
        self.client.set_model_version_tag(self.model_name, version, "production_reason", reason)
        return manifest

    # --- evaluation file --------------------------------------------------------------------

    def _trained_at(self, version: Any, run: Any) -> tuple[str | None, str | None]:
        """(time, what it is). A bootstrap registers a model trained earlier, outside MLflow: the
        best evidence is the time of its file, and only while that is still the same file."""
        if version.tags.get("gate") != "bootstrap":
            return _iso(run.info.end_time / 1000), "training run"
        source = self.repo_root / str(run.data.params.get("artifact", ""))
        if source.is_file() and tracking.file_sha256(source) == version.tags.get("artifact_sha256"):
            return _iso(source.stat().st_mtime), "model file"
        return None, None

    def export_evaluation(self, version: str, datasets: Datasets) -> Path:
        """Score ``version`` on the validation and sealed test rows and store its predictions."""
        from ml.models.categorizer.tfidf_model import TfidfCategorizer
        from ml.registry.evaluation_export import build_evaluation

        mv = self.client.get_model_version(self.model_name, version)
        run = self.client.get_run(str(mv.run_id))
        artifact = _uri_to_path(str(mv.source))
        if tracking.file_sha256(artifact) != mv.tags.get("artifact_sha256"):
            raise ManifestError(f"version {version}: artifact hash differs from the registry")
        splits = {"validation": (datasets.val_texts, datasets.val_labels)}
        if datasets.test_texts is not None and datasets.test_labels is not None:
            splits["final_test"] = (datasets.test_texts, datasets.test_labels)
        trained_at, trained_at_basis = self._trained_at(mv, run)
        evaluation = build_evaluation(
            TfidfCategorizer.load(artifact),
            splits=splits,
            reference_pool=datasets.reference_pool,
        )
        path = self.evaluations_dir / f"{version}.json"
        _atomic_write_json(
            path,
            {
                **evaluation,
                "model_name": self.model_name,
                "registry_version": str(version),
                "model_version": str(mv.tags.get("model_label", f"r{version}")),
                "artifact_sha256": mv.tags.get("artifact_sha256"),
                "mlflow_run_id": str(mv.run_id),
                "git_commit": run.data.tags.get("mlflow.source.git.commit", "unknown"),
                "trained_at": trained_at,
                "trained_at_basis": trained_at_basis,
                "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
            },
            indent=None,
        )
        return path

    def try_export_evaluation(self, version: str, datasets: Datasets) -> None:
        """The file feeds a report, so failing to write it must not undo a registration."""
        try:
            self.export_evaluation(version, datasets)
        except Exception:
            logger.exception("No evaluation file for version %s", version)

    # --- history ----------------------------------------------------------------------------

    def append_history(self, entry: dict[str, Any]) -> None:
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        with self.history_path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat(timespec="seconds")


def _gate_metrics(result: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "candidate_val_macro_f1",
        "candidate_val_weighted_f1",
        "current_val_macro_f1",
        "current_val_weighted_f1",
        "delta_macro_f1",
        "bootstrap_noise_se",
        "min_class_delta",
        "raw_feedback_rows",
        "validated_feedback_rows",
        "feedback_train_rows",
    )
    metrics: dict[str, Any] = {k: result[k] for k in keys if k in result}
    metrics["feedback_validation"] = result.get("feedback_validation", {})
    metrics["class_delta"] = result.get("class_deltas", {})
    if result.get("sealed_final_test_report"):
        metrics["sealed_test"] = result["sealed_final_test_report"]
    return metrics


def bootstrap(
    *,
    artifact: Path = BOOTSTRAP_ARTIFACT,
    label: str = "v3.0",
    registry: Registry | None = None,
    datasets: Datasets | None = None,
) -> dict[str, Any]:
    """Register an existing artifact (v3 by default) and make it ``production``."""
    from ml.models.categorizer.retrain import _evaluate_model
    from ml.models.categorizer.tfidf_model import TfidfCategorizer

    reg = registry or Registry()
    ds = datasets or load_datasets()
    model = TfidfCategorizer.load(artifact)
    val_macro, val_weighted, val_cls, _ = _evaluate_model(model, ds.val_texts, ds.val_labels)
    metrics: dict[str, Any] = {
        "val_macro_f1": val_macro,
        "val_weighted_f1": val_weighted,
        "val_class_f1": val_cls,
    }
    if ds.test_texts is not None and ds.test_labels is not None:
        t_macro, t_weighted, _, _ = _evaluate_model(model, ds.test_texts, ds.test_labels)
        metrics["sealed_test"] = {"macro_f1": t_macro, "weighted_f1": t_weighted}
    version, run_id = reg.register(
        artifact,
        label=label,
        run_name=f"categorizer_bootstrap_{label}",
        params={"source": "existing artifact", "artifact": tracking.rel(artifact)},
        metrics=metrics,
        data=[*ds.files, artifact],
        tags={"gate": "bootstrap"},
    )
    reg.set_alias(CANDIDATE, version)
    reg.try_export_evaluation(version, ds)
    manifest = reg.move_production(version, reason="bootstrap")
    entry = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "event": "bootstrap",
        "registry_version": version,
        "model_version": label,
        "mlflow_run_id": run_id,
        "promoted": True,
        "metrics": {"val_macro_f1": round(val_macro, 6)},
    }
    reg.append_history(entry)
    return {"registry_version": version, "mlflow_run_id": run_id, "manifest": manifest}


RetrainFn = Callable[..., dict[str, Any]]


def run_retrain(
    feedback: Sequence[Any],
    *,
    min_corrections: int,
    min_merchants: int | None = None,
    registry: Registry | None = None,
    datasets: Datasets | None = None,
    candidate_label: str | None = None,
    requested_by: str = "unknown",
    retrain_fn: RetrainFn | None = None,
) -> dict[str, Any]:
    """Train a candidate on base data + corrections, register it, and apply the gate.

    A trained candidate always becomes a registry version with the ``candidate`` alias;
    ``production`` (and the manifest) move only when the gate passes. With too little feedback no
    candidate exists, so only the history records the rejection.
    """
    from ml.models.categorizer.retrain import (
        DEFAULT_MIN_MERCHANTS,
        FeedbackRecord,
        eligible_feedback_groups,
        retrain_categorizer,
    )

    reg = registry or Registry()
    ds = datasets or load_datasets()
    current = reg.production_artifact()
    if current is None:
        raise ManifestError("No production model: run `python -m ml.registry.lifecycle bootstrap`")
    production_before = reg.alias_version(PRODUCTION)
    records = [r if isinstance(r, FeedbackRecord) else FeedbackRecord(**r) for r in feedback]
    eligible = eligible_feedback_groups(records, min_corrections=min_corrections)
    label = candidate_label or f"v{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"

    with tempfile.TemporaryDirectory(prefix="lumen-retrain-") as tmp:
        feedback_snapshot = Path(tmp) / "feedback_snapshot.json"
        feedback_snapshot.write_text(
            json.dumps([_record(r) for r in records]),
            encoding="utf-8",
        )
        result = (retrain_fn or retrain_categorizer)(
            train_texts=ds.train_texts,
            train_labels=ds.train_labels,
            val_texts=ds.val_texts,
            val_labels=ds.val_labels,
            test_texts=ds.test_texts,
            test_labels=ds.test_labels,
            feedback_samples=records,
            min_corrections=min_corrections,
            min_merchants=DEFAULT_MIN_MERCHANTS if min_merchants is None else min_merchants,
            current_artifact_path=current,
            output_dir=Path(tmp),
            candidate_version=label,
            always_save=True,
        )
        promoted = bool(result["promoted"])
        version: str | None = None
        run_id: str | None = None
        if result["candidate_artifact_path"] is not None:
            version, run_id = reg.register(
                Path(str(result["candidate_artifact_path"])),
                label=label,
                run_name=f"categorizer_retrain_{label}",
                params={
                    "min_corrections": min_corrections,
                    "min_merchants": result["min_merchants"],
                    "eligible_merchants": len(eligible),
                    "gate_rule": result["gate_rule"],
                    "production_version_before": production_before,
                    "requested_by": requested_by,
                },
                metrics=_gate_metrics(result),
                data=[*ds.files, current, feedback_snapshot],
                tags={
                    "gate": "promoted" if promoted else "rejected",
                    "gate_reasons": "; ".join(result["reasons"]) or "passed",
                },
            )
    if version is not None:
        reg.set_alias(CANDIDATE, version)
        reg.try_export_evaluation(version, ds)
    manifest = (
        reg.move_production(version, reason="gate passed")
        if promoted and version is not None
        else None
    )
    metric_keys = (
        "candidate_val_macro_f1",
        "current_val_macro_f1",
        "delta_macro_f1",
        "bootstrap_noise_se",
        "min_class_delta",
        "validated_feedback_rows",
        "feedback_train_rows",
        "raw_feedback_rows",
    )
    summary = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "event": "retrain",
        "promoted": promoted,
        "reasons": result["reasons"],
        "gate_rule": result["gate_rule"],
        "registry_version": version,
        "model_version": label if version is not None else None,
        "production_version": reg.alias_version(PRODUCTION),
        "production_version_before": production_before,
        "mlflow_run_id": run_id,
        "requested_by": requested_by,
        "min_corrections": min_corrections,
        "min_merchants": result["min_merchants"],
        "eligible_merchants": {m: list(v) for m, v in eligible.items()},
        "feedback_validation": result.get("feedback_validation"),
        "metrics": {k: result[k] for k in metric_keys if k in result},
        "sealed_final_test_report": result.get("sealed_final_test_report"),
    }
    reg.append_history(summary)
    # The per-example detail names merchants and texts, so it goes to the operator who asked for
    # the retrain but not into the history, whose aggregates every user's Model Health shows.
    return {
        **summary,
        "feedback_examples": result.get("feedback_examples", []),
        "manifest": manifest,
    }


def _record(r: Any) -> dict[str, str]:
    return {
        "user_id": r.user_id,
        "merchant_norm": r.merchant_norm,
        "description": r.description,
        "user_label": r.user_label,
        "txn_id": r.txn_id,
    }


def rollback(*, to_version: str | None = None, registry: Registry | None = None) -> dict[str, Any]:
    """Point ``production`` back at ``to_version`` (default: the version before the current)."""
    reg = registry or Registry()
    manifest = reg.read_manifest()
    target = to_version or (manifest or {}).get("previous_version")
    if not target:
        raise ManifestError("Nothing to roll back to: no previous production version recorded")
    current = reg.alias_version(PRODUCTION)
    new_manifest = reg.move_production(str(target), reason=f"rollback from {current}")
    reg.append_history(
        {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "event": "rollback",
            "promoted": True,
            "registry_version": str(target),
            "model_version": new_manifest["model_version"],
            "production_version_before": current,
            "mlflow_run_id": new_manifest["mlflow_run_id"],
        }
    )
    return new_manifest


def export_evaluations(
    *, registry: Registry | None = None, datasets: Datasets | None = None
) -> dict[str, Any]:
    """Evaluation files for every registered version, e.g. those registered before the files
    existed. Reads the stored models; trains, registers and promotes nothing."""
    reg = registry or Registry()
    ds = datasets or load_datasets()
    versions = reg.client.search_model_versions(f"name='{reg.model_name}'")
    numbers = sorted((str(v.version) for v in versions), key=int)
    return {
        v: {"file": tracking.rel(path, reg.repo_root), "bytes": path.stat().st_size}
        for v in numbers
        for path in [reg.export_evaluation(v, ds)]
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Categoriser registry lifecycle")
    sub = parser.add_subparsers(dest="command", required=True)
    boot = sub.add_parser("bootstrap", help="Register the v3 artifact as production")
    boot.add_argument("--artifact", type=Path, default=BOOTSTRAP_ARTIFACT)
    boot.add_argument("--label", default="v3.0")
    sub.add_parser("status", help="Show aliases and the exported manifest")
    rb = sub.add_parser("rollback", help="Move production back to an earlier version")
    rb.add_argument("--to", dest="to_version", default=None)
    sub.add_parser("export-evaluations", help="(Re)write the evaluation file of every version")
    args = parser.parse_args(argv)

    out: dict[str, Any]
    if args.command == "bootstrap":
        out = bootstrap(artifact=args.artifact, label=args.label)
    elif args.command == "export-evaluations":
        out = export_evaluations()
    elif args.command == "rollback":
        out = rollback(to_version=args.to_version)
    else:
        reg = Registry()
        out = {
            "production": reg.alias_version(PRODUCTION),
            "candidate": reg.alias_version(CANDIDATE),
            "manifest": reg.read_manifest(),
        }
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
