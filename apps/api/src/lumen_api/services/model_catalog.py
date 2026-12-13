"""What the trainer exported about each model: manifests, history, evaluation files, model cards.

Plain files under ``ml/``; nothing here talks to MLflow. Parsed files are cached until they change.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from lumen_api.domain.model_monitoring import (
    DriftReference,
    ReferenceFeature,
    StoredPredictions,
)

T = TypeVar("T")

CATEGORIZER = "categorizer"
_VERSION_RE = re.compile(r"[0-9]{1,9}")
_CARD_LISTS = {
    "Intended use": "intended_use",
    "Limitations": "limitations",
    "Data sources": "data_sources",
    "What is simulated": "simulated",
}


@dataclass(frozen=True, slots=True)
class ModelSpec:
    name: str
    title: str
    purpose: str
    manifest: str
    card: str


MODELS: tuple[ModelSpec, ...] = (
    ModelSpec(
        CATEGORIZER,
        "Categoriser",
        "Suggests a category for each transaction.",
        "ml/artifacts/categorizer/production.manifest.json",
        "ml/model_cards/categorizer.md",
    ),
    ModelSpec(
        "forecaster",
        "Forecaster",
        "Estimates spending for the coming days.",
        "ml/artifacts/forecaster/production.manifest.json",
        "ml/model_cards/forecaster.md",
    ),
    ModelSpec(
        "anomaly",
        "Anomaly detector",
        "Points out unusual transactions.",
        "ml/artifacts/anomaly/production.manifest.json",
        "ml/model_cards/anomaly.md",
    ),
    ModelSpec(
        "recurring",
        "Recurring detector",
        "Finds subscriptions, rent and bills.",
        "ml/artifacts/recurring/production.manifest.json",
        "ml/model_cards/recurring.md",
    ),
)


@dataclass(frozen=True, slots=True)
class ManifestInfo:
    """One exported manifest, whichever model it describes."""

    manifest_sha256: str
    model_version: str
    training: str  # trained | fitted_per_user | rules
    exported_at: datetime | None
    registry_version: str | None = None
    artifact_sha256: str | None = None
    artifact_path: str | None = None
    mlflow_run_id: str | None = None
    git_commit: str | None = None
    metrics: dict[str, float] = field(default_factory=dict)
    metrics_note: str | None = None
    thresholds_version: str | None = None
    thresholds_sha256: str | None = None
    thresholds: dict[str, Any] = field(default_factory=dict)
    data_hashes: dict[str, str] = field(default_factory=dict)
    #: Source files that no longer match the ones the metrics were measured on.
    changed_sources: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EvaluationFile:
    """Stored predictions and training reference of one categoriser version."""

    registry_version: str
    model_version: str
    trained_at: datetime | None
    trained_at_basis: str | None
    git_commit: str | None
    mlflow_run_id: str | None
    splits: dict[str, StoredPredictions]
    reference: DriftReference | None


@dataclass(frozen=True, slots=True)
class ModelCard:
    intended_use: list[str]
    limitations: list[str]
    data_sources: list[str]
    simulated: list[str]
    path: str


@dataclass(frozen=True, slots=True)
class GateResult:
    """The two checks of a retrain (ADR-0016). A value is None when that run did not record it."""

    rule: str | None
    feedback_p_value: float | None
    feedback_alpha: float | None
    feedback_passed: bool | None
    feedback_examples: int | None
    production_feedback_accuracy: float | None
    candidate_feedback_accuracy: float | None
    production_val_macro_f1: float | None
    candidate_val_macro_f1: float | None
    delta_macro_f1: float | None
    delta_macro_f1_allowance: float | None
    min_class_delta: float | None
    corrections: int | None
    corrected_merchants: int | None


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    at: datetime | None
    event: str  # bootstrap | retrain | rollback | evaluation
    decision: str  # promoted | rejected | registered | restored | measured
    registry_version: str | None
    model_version: str | None
    mlflow_run_id: str | None
    git_commit: str | None
    reasons: list[str] = field(default_factory=list)
    gate: GateResult | None = None


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _text_sha256(path: Path) -> str | None:
    """SHA-256 with LF line endings, as ml/registry/component_manifest.py writes it."""
    try:
        return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return None


_CACHE: dict[Path, tuple[tuple[int, int], Any]] = {}


def _cached(path: Path, parse: Callable[[bytes], T]) -> T | None:
    """``parse`` of the file's bytes, or None when it is missing or unreadable."""
    try:
        stat = path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        hit = _CACHE.get(path)
        if hit is not None and hit[0] == key:
            value: T = hit[1]
            return value
        parsed = parse(path.read_bytes())
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None
    _CACHE[path] = (key, parsed)
    return parsed


def _parse_evaluation(raw: bytes) -> EvaluationFile:
    doc = json.loads(raw)
    labels, bands = tuple(doc["labels"]), list(doc["bands"])
    reference = doc.get("reference")
    return EvaluationFile(
        registry_version=str(doc["registry_version"]),
        model_version=str(doc["model_version"]),
        trained_at=_when(doc.get("trained_at")),
        trained_at_basis=doc.get("trained_at_basis"),
        git_commit=doc.get("git_commit"),
        mlflow_run_id=doc.get("mlflow_run_id"),
        splits={
            name: StoredPredictions(
                labels=labels,
                true=tuple(s["true"]),
                predicted=tuple(s["predicted"]),
                confidence=tuple(c / 10_000 for c in s["confidence_bp"]),
                band=tuple(bands[i] for i in s["band"]),
            )
            for name, s in doc["splits"].items()
        },
        reference=(
            DriftReference(
                source=str(reference["source"]),
                rows=int(reference["rows"]),
                features={
                    name: ReferenceFeature(
                        edges=tuple(f.get("edges", ())), labels=tuple(f.get("labels", ()))
                    )
                    for name, f in reference["features"].items()
                },
                counts=reference["counts"],
            )
            if reference
            else None
        ),
    )


def _plain(text: str) -> str:
    """A Markdown list item as plain text."""
    return re.sub(r"[`*]|\[([^\]]+)\]\([^)]*\)", lambda m: m.group(1) or "", text).strip()


def _parse_card(text: str, path: str) -> ModelCard | None:
    lists: dict[str, list[str]] = {}
    current: list[str] | None = None
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip() == "At a glance"
            current = None
        elif inside and line.startswith("### "):
            key = _CARD_LISTS.get(line[4:].strip())
            current = lists.setdefault(key, []) if key else None
        elif current is not None and line.startswith("- "):
            current.append(_plain(line[2:]))
    if set(lists) != set(_CARD_LISTS.values()):
        return None
    return ModelCard(path=path, **lists)


def _gate(entry: dict[str, Any]) -> GateResult | None:
    if entry.get("event") != "retrain":
        return None
    feedback = entry.get("feedback_validation") or {}
    metrics = entry.get("metrics") or {}
    merchants = entry.get("eligible_merchants")
    passed = feedback.get("passed")
    return GateResult(
        rule=entry.get("gate_rule"),
        feedback_p_value=_number(feedback.get("p_value")),
        feedback_alpha=_number(feedback.get("alpha")),
        feedback_passed=passed if isinstance(passed, bool) else None,
        feedback_examples=_count(feedback.get("examples")),
        production_feedback_accuracy=_number(feedback.get("production_accuracy")),
        candidate_feedback_accuracy=_number(feedback.get("candidate_accuracy")),
        production_val_macro_f1=_number(metrics.get("current_val_macro_f1")),
        candidate_val_macro_f1=_number(metrics.get("candidate_val_macro_f1")),
        delta_macro_f1=_number(metrics.get("delta_macro_f1")),
        delta_macro_f1_allowance=_number(metrics.get("bootstrap_noise_se")),
        min_class_delta=_number(metrics.get("min_class_delta")),
        corrections=_count(metrics.get("raw_feedback_rows")),
        # The names stay out: they come from every account's corrections.
        corrected_merchants=len(merchants) if isinstance(merchants, dict) else None,
    )


def _decision(entry: dict[str, Any]) -> str:
    event = entry.get("event")
    if event == "retrain":
        return "promoted" if entry.get("promoted") else "rejected"
    return {"bootstrap": "registered", "rollback": "restored"}.get(str(event), "registered")


class ModelCatalog:
    def __init__(
        self,
        *,
        root: Path,
        categorizer_manifest: Path | None,
        history_path: Path,
        evaluations_dir: Path,
    ) -> None:
        self._root = root
        self._categorizer_manifest = categorizer_manifest
        self._history_path = history_path
        self._evaluations_dir = evaluations_dir

    def _manifest_path(self, spec: ModelSpec) -> Path | None:
        if spec.name == CATEGORIZER:
            return self._categorizer_manifest
        return self._root / spec.manifest

    def manifest(self, spec: ModelSpec) -> ManifestInfo | None:
        path = self._manifest_path(spec)
        doc = (
            _cached(path, lambda raw: (hashlib.sha256(raw).hexdigest(), json.loads(raw)))
            if (path is not None)
            else None
        )
        if doc is None or not doc[1].get("model_version"):
            return None
        sha, raw = doc
        thresholds = raw.get("thresholds") or {}
        values = thresholds.get("values") or {}
        sources: dict[str, str] = raw.get("source_sha256") or {}
        return ManifestInfo(
            manifest_sha256=sha,
            model_version=str(raw["model_version"]),
            training=str(raw.get("training", "trained")),
            exported_at=_when(raw.get("evaluated_at") or raw.get("exported_at")),
            registry_version=raw.get("registry_version"),
            artifact_sha256=raw.get("artifact_sha256"),
            artifact_path=raw.get("artifact_path"),
            mlflow_run_id=raw.get("mlflow_run_id"),
            git_commit=raw.get("git_commit"),
            metrics={
                str(k): float(v)
                for k, v in (raw.get("metrics") or {}).items()
                if _number(v) is not None
            },
            metrics_note=raw.get("metrics_note"),
            thresholds_version=str(values["version"]) if "version" in values else None,
            thresholds_sha256=thresholds.get("sha256"),
            thresholds=dict(values),
            data_hashes=dict(raw.get("data_hashes") or {}),
            changed_sources=tuple(
                name for name, sha in sources.items() if _text_sha256(self._root / name) != sha
            ),
        )

    def evaluation(self, registry_version: str) -> EvaluationFile | None:
        if not _VERSION_RE.fullmatch(registry_version):
            return None
        return _cached(self._evaluations_dir / f"{registry_version}.json", _parse_evaluation)

    def evaluation_versions(self) -> list[str]:
        """Registry versions with an evaluation file, newest first."""
        if not self._evaluations_dir.is_dir():
            return []
        names = (p.stem for p in self._evaluations_dir.glob("*.json"))
        return sorted((n for n in names if _VERSION_RE.fullmatch(n)), key=int, reverse=True)

    def history(self, spec: ModelSpec) -> list[HistoryEntry]:
        """Newest first. The models without a registry have one entry: their latest evaluation."""
        if spec.name != CATEGORIZER:
            manifest = self.manifest(spec)
            if manifest is None:
                return []
            return [
                HistoryEntry(
                    at=manifest.exported_at,
                    event="evaluation",
                    decision="measured",
                    registry_version=None,
                    model_version=manifest.model_version,
                    mlflow_run_id=manifest.mlflow_run_id,
                    git_commit=manifest.git_commit,
                )
            ]
        entries: list[HistoryEntry] = []
        for entry in self._raw_history():
            version = entry.get("registry_version")
            evaluation = self.evaluation(str(version)) if version is not None else None
            entries.append(
                HistoryEntry(
                    at=_when(entry.get("at")),
                    event=str(entry.get("event", "unknown")),
                    decision=_decision(entry),
                    registry_version=str(version) if version is not None else None,
                    model_version=entry.get("model_version"),
                    mlflow_run_id=entry.get("mlflow_run_id"),
                    git_commit=evaluation.git_commit if evaluation is not None else None,
                    reasons=[str(r) for r in entry.get("reasons") or []],
                    gate=_gate(entry),
                )
            )
        return entries

    def _raw_history(self) -> list[dict[str, Any]]:
        try:
            lines = self._history_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out: list[dict[str, Any]] = []
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                out.append(entry)
        return out[::-1]

    def card(self, spec: ModelSpec) -> ModelCard | None:
        return _cached(
            self._root / spec.card, lambda raw: _parse_card(raw.decode("utf-8"), spec.card)
        )
