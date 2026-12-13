"""Manifests of the models that are not trained into an artifact: forecaster, anomaly detector and
recurring detector.

Their "model" is code plus a committed config, so the manifest records the SHA-256 of both beside
the metrics of the evaluation run that measured them. The evaluation scripts write it through
:class:`ml.output_guard.OutputGuard`, which adds the MLflow run ID; ``--promote`` installs it at
``ml/artifacts/<component>/production.manifest.json`` (committed). The API reads it and reports when
the code has changed since.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from ml import tracking

COMPONENT_MANIFEST_SCHEMA = 1


def manifest_path(component: str, repo_root: Path = tracking.REPO_ROOT) -> Path:
    return repo_root / "ml/artifacts" / component / "production.manifest.json"


def text_sha256(path: Path) -> str:
    """SHA-256 with LF line endings, so a Windows checkout and a container agree."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def build_component_manifest(
    *,
    component: str,
    model_version: str,
    training: str,
    sources: Sequence[str],
    metrics: Mapping[str, Any],
    metrics_note: str,
    thresholds_path: str | None = None,
    repo_root: Path = tracking.REPO_ROOT,
) -> dict[str, Any]:
    """``training`` is ``fitted_per_user`` (fitted on each user's history when it runs) or ``rules``
    (nothing is fitted; thresholds were tuned offline)."""
    thresholds: dict[str, Any] = {}
    if thresholds_path is not None:
        config = repo_root / thresholds_path
        thresholds = {
            "path": thresholds_path,
            "sha256": text_sha256(config),
            "values": yaml.safe_load(config.read_text(encoding="utf-8")),
        }
    return {
        "schema": COMPONENT_MANIFEST_SCHEMA,
        "model_name": f"lumen-{component}",
        "model_version": model_version,
        "training": training,
        "source_sha256": {s: text_sha256(repo_root / s) for s in sorted(sources)},
        "thresholds": thresholds,
        "metrics": dict(sorted(tracking.flatten_metrics(metrics).items())),
        "metrics_note": metrics_note,
        "data_hashes": {},
        "git_commit": tracking.git_commit(repo_root),
        "evaluated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "mlflow_run_id": None,
    }
