"""Load the categoriser from the production manifest the trainer exports (no MLflow needed).

The manifest (``ml/artifacts/categorizer/production.manifest.json``) names the registry version,
the artifact path and its SHA-256. The artifact is loaded only if its hash matches; on a mismatch
the process keeps serving the last model that did verify (or the rules fallback) and reports the
error at /health. The manifest is re-checked on use (a ``stat``), so a promotion or rollback is
picked up without a restart.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lumen_api.domain.entities import LoadedModelStatus
from lumen_api.services.ml_service import (
    LoadedCategorizerBundle,
    load_categorizer_bundle,
    rules_fallback_bundle,
)

logger = logging.getLogger("lumen_api.ml")

_REQUIRED = ("model_name", "registry_version", "model_version", "artifact_path", "artifact_sha256")


class ManifestError(RuntimeError):
    """The manifest is unreadable or its artifact does not match the recorded hash."""


@dataclass(frozen=True, slots=True)
class ModelManifest:
    model_name: str
    registry_version: str
    model_version: str
    artifact_path: str
    artifact_sha256: str
    mlflow_run_id: str | None = None
    previous_version: str | None = None
    sklearn_version: str | None = None
    exported_at: str | None = None
    metrics: dict[str, float] = field(default_factory=dict)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest(path: Path) -> ModelManifest:
    try:
        raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    missing = [k for k in _REQUIRED if not raw.get(k)]
    if missing:
        raise ManifestError(f"manifest {path} is missing {', '.join(missing)}")
    metrics = {
        str(k): float(v)
        for k, v in (raw.get("metrics") or {}).items()
        if isinstance(v, int | float) and not isinstance(v, bool)
    }
    return ModelManifest(
        model_name=str(raw["model_name"]),
        registry_version=str(raw["registry_version"]),
        model_version=str(raw["model_version"]),
        artifact_path=str(raw["artifact_path"]),
        artifact_sha256=str(raw["artifact_sha256"]),
        mlflow_run_id=raw.get("mlflow_run_id"),
        previous_version=raw.get("previous_version"),
        sklearn_version=raw.get("sklearn_version"),
        exported_at=raw.get("exported_at"),
        metrics=metrics,
    )


def verified_artifact(manifest: ModelManifest, repo_root: Path) -> Path:
    path = Path(manifest.artifact_path)
    if not path.is_absolute():
        path = repo_root / path
    if not path.is_file():
        raise ManifestError(f"artifact {path} for version {manifest.registry_version} is missing")
    actual = sha256_file(path)
    if actual != manifest.artifact_sha256:
        raise ManifestError(
            f"artifact hash mismatch for version {manifest.registry_version}: manifest "
            f"{manifest.artifact_sha256[:12]}, file {actual[:12]}; refusing to load"
        )
    return path


class ManifestModelLoader:
    """Process-wide holder of the manifest-loaded categoriser and its status."""

    def __init__(self, *, model_name: str) -> None:
        self._model_name = model_name
        self._key: tuple[str, int, int] | None = None
        self._bundle: LoadedCategorizerBundle | None = None
        self._last_good: LoadedCategorizerBundle | None = None
        self.status: LoadedModelStatus | None = None

    def load(self, manifest_path: Path, repo_root: Path) -> LoadedCategorizerBundle | None:
        """The bundle for the current manifest, or None when there is no manifest file."""
        try:
            st = manifest_path.stat()
        except FileNotFoundError:
            return None
        key = (str(manifest_path), st.st_mtime_ns, st.st_size)
        if key == self._key and self._bundle is not None:
            return self._bundle
        now = datetime.now(UTC)
        try:
            manifest = read_manifest(manifest_path)
            artifact = verified_artifact(manifest, repo_root)
            bundle = load_categorizer_bundle(
                model_name=self._model_name,
                artifact_path=str(artifact),
                model_version=manifest.model_version,
            )
            if bundle.is_fallback:
                raise ManifestError(
                    f"artifact for version {manifest.registry_version} failed to load"
                )
            warning = None
            installed = _sklearn_version()
            if manifest.sklearn_version and installed and manifest.sklearn_version != installed:
                trained = manifest.sklearn_version
                warning = f"trained with scikit-learn {trained}, serving with {installed}"
                logger.warning("Categoriser %s: %s", manifest.model_version, warning)
            self._last_good = bundle
            self.status = LoadedModelStatus(
                source="manifest",
                model_name=manifest.model_name,
                model_version=manifest.model_version,
                registry_version=manifest.registry_version,
                artifact_sha256=manifest.artifact_sha256,
                mlflow_run_id=manifest.mlflow_run_id,
                manifest_path=str(manifest_path),
                warning=warning,
                loaded_at=now,
                metrics=manifest.metrics,
            )
            logger.info(
                "Serving categoriser %s (registry version %s) from manifest",
                manifest.model_version,
                manifest.registry_version,
            )
        except ManifestError as exc:
            logger.error("Refusing manifest %s: %s", manifest_path, exc)
            bundle = self._last_good or rules_fallback_bundle()
            self.status = LoadedModelStatus(
                source="manifest_rejected",
                model_name=bundle.model_name,
                model_version=bundle.model_version,
                manifest_path=str(manifest_path),
                error=str(exc),
                loaded_at=now,
            )
        self._key = key
        self._bundle = bundle
        return bundle

    def reset(self) -> None:
        self._key = None
        self._bundle = None
        self._last_good = None
        self.status = None


def _sklearn_version() -> str | None:
    try:
        import sklearn  # type: ignore[import-untyped]
    except ImportError:
        return None
    return str(sklearn.__version__)
