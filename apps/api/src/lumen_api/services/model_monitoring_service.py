"""Model Health: which models are live, how they were judged, and whether traffic still looks like
the data they were trained on (ADR-0019).

Reads the trainer's exported files and this database. It never opens MLflow and never fits
anything. ``refresh`` is the only writer; the Celery beat schedule calls it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid5

from lumen_api.domain.audit import AuditAction, AuditActor
from lumen_api.domain.entities import LoadedModelStatus, ModelVersion
from lumen_api.domain.errors import NotFoundError
from lumen_api.domain.model_monitoring import (
    ALL_BANDS,
    CONFIDENCE_BANDS,
    MIN_DRIFT_ROWS,
    PSI_DRIFT,
    PSI_WATCH,
    AccuracyPoint,
    Calibration,
    ClassMetrics,
    ConfidenceCount,
    DailyAccuracy,
    DriftPoint,
    ModelStatus,
    MonitoringScope,
    ReferenceFeature,
    accuracy_over_time,
    calibration,
    class_metrics,
    confusion_matrix,
    drift_status,
    measure_drift,
)
from lumen_api.domain.repositories import MlRepository, MonitoringRepository
from lumen_api.services.audit_service import AuditTrail
from lumen_api.services.model_catalog import (
    CATEGORIZER,
    MODELS,
    EvaluationFile,
    HistoryEntry,
    ManifestInfo,
    ModelCard,
    ModelCatalog,
    ModelSpec,
)

#: One point covers this many days. The demo account has about five transactions a day, so a
#: shorter window would be mostly sampling noise.
DRIFT_WINDOW_DAYS = 30
DRIFT_STEP_DAYS = 7
DRIFT_POINTS = 13
ACCURACY_PERIOD_DAYS = 14
CONFIDENCE_BUCKETS = 10

NO_DRIFT_POINTS = (
    "No drift result for the live version yet. The check runs every few minutes and needs "
    "transactions categorised by this version."
)
#: One audit entry per trainer decision: the id is derived from it, so reading again adds nothing.
_HISTORY_NAMESPACE = UUID("5d0c7c1e-5a1f-4c53-9d51-0f4a0f1b7c42")
_DECISION_ACTIONS = {
    "registered": AuditAction.MODEL_REGISTERED,
    "promoted": AuditAction.MODEL_PROMOTED,
    "rejected": AuditAction.MODEL_REJECTED,
    "restored": AuditAction.MODEL_RESTORED,
}
NOT_CATEGORIZER = "Only the categoriser stores a prediction for every transaction."


@dataclass(frozen=True, slots=True)
class ModelSummary:
    name: str
    title: str
    purpose: str
    status: ModelStatus
    status_reason: str
    served_version: str | None
    manifest: ManifestInfo | None
    #: The active ``model_versions`` row, or None until the first monitoring run.
    registered: ModelVersion | None
    trained_at: datetime | None
    trained_at_basis: str | None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ModelDetail:
    summary: ModelSummary
    card: ModelCard | None


@dataclass(frozen=True, slots=True)
class ModelDrift:
    monitored: bool
    reason: str | None
    model_version: str | None
    status: ModelStatus
    computed_at: datetime | None
    watch_threshold: float
    drift_threshold: float
    min_rows: int
    window_days: int
    reference_source: str | None
    reference_rows: int | None
    features: Mapping[str, ReferenceFeature]
    points: list[DriftPoint]


@dataclass(frozen=True, slots=True)
class BandAccuracy:
    band: str
    rows: int
    correct: int


@dataclass(frozen=True, slots=True)
class OnlineAccuracyReport:
    available: bool
    reason: str | None
    period_days: int
    #: Versions that made the scored predictions, e.g. before and after a promotion.
    model_versions: list[str]
    bands: list[BandAccuracy]
    points: list[AccuracyPoint]


@dataclass(frozen=True, slots=True)
class SplitCalibration:
    split: str
    #: True when the confidences were fitted on these rows, which makes the error optimistic.
    used_for_calibration: bool
    result: Calibration


@dataclass(frozen=True, slots=True)
class CalibrationReport:
    available: bool
    reason: str | None
    registry_version: str | None
    model_version: str | None
    versions: list[str]
    splits: list[SplitCalibration]


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    available: bool
    reason: str | None
    registry_version: str | None
    model_version: str | None
    versions: list[str]
    split: str
    rows: int
    correct: int
    labels: list[str]
    classes: list[ClassMetrics]
    confusion: list[list[int]]


@dataclass(frozen=True, slots=True)
class ConfidenceReport:
    available: bool
    reason: str | None
    model_version: str | None
    buckets: int
    window_days: int
    rows: int
    counts: list[ConfidenceCount]


@dataclass(frozen=True, slots=True)
class MonitoringRun:
    model_versions_changed: list[str]
    scopes: int
    points: int


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ModelMonitoringService:
    def __init__(
        self,
        *,
        catalog: ModelCatalog,
        ml_repo: MlRepository,
        monitoring_repo: MonitoringRepository,
        model_status: Callable[[], LoadedModelStatus],
        served_versions: Mapping[str, Callable[[], str]],
        registry_names: Mapping[str, str],
        clock: Callable[[], datetime] = _utc_now,
        audit: AuditTrail | None = None,
    ) -> None:
        """``served_versions`` gives the version this process runs for each model without a
        registry; ``registry_names`` maps a model to its ``model_versions.name``."""
        self._audit = audit
        self._catalog = catalog
        self._ml = ml_repo
        self._repo = monitoring_repo
        self._model_status = model_status
        self._served_versions = served_versions
        self._registry_names = registry_names
        self._clock = clock

    @staticmethod
    def _spec(name: str) -> ModelSpec:
        for spec in MODELS:
            if spec.name == name:
                return spec
        raise NotFoundError(code="MODEL_NOT_FOUND", message=f"No model is called {name!r}.")

    # --- models -----------------------------------------------------------------------------

    async def list_models(self, scope: MonitoringScope) -> list[ModelSummary]:
        return [await self._summary(spec, scope) for spec in MODELS]

    async def get_model(self, name: str, scope: MonitoringScope) -> ModelDetail:
        spec = self._spec(name)
        return ModelDetail(summary=await self._summary(spec, scope), card=self._catalog.card(spec))

    async def _summary(self, spec: ModelSpec, scope: MonitoringScope) -> ModelSummary:
        manifest = self._catalog.manifest(spec)
        registered = await self._ml.get_active_model_version(self._registry_names[spec.name])
        warnings: list[str] = []
        trained_at: datetime | None = None
        basis: str | None = None
        if spec.name == CATEGORIZER:
            loaded = self._model_status()
            served = loaded.model_version
            warnings += [w for w in (loaded.error, loaded.warning) if w]
            verified = loaded.source == "manifest"
            evaluation = (
                self._catalog.evaluation(manifest.registry_version)
                if manifest is not None and manifest.registry_version
                else None
            )
            if evaluation is not None:
                trained_at, basis = evaluation.trained_at, evaluation.trained_at_basis
        else:
            served = self._served_versions[spec.name]()
            verified = True
            if manifest is not None and manifest.changed_sources:
                changed = ", ".join(manifest.changed_sources)
                warnings.append(f"The code changed after these figures were measured: {changed}.")
        if manifest is not None and served != manifest.model_version:
            warnings.append(
                f"The app runs {served}; these figures belong to {manifest.model_version}."
            )
        status, reason = await self._status(spec, scope, manifest, served, verified=verified)
        return ModelSummary(
            name=spec.name,
            title=spec.title,
            purpose=spec.purpose,
            status=status,
            status_reason=reason,
            served_version=served,
            manifest=manifest,
            registered=registered,
            trained_at=trained_at,
            trained_at_basis=basis,
            warnings=warnings,
        )

    async def _status(
        self,
        spec: ModelSpec,
        scope: MonitoringScope,
        manifest: ManifestInfo | None,
        served: str,
        *,
        verified: bool,
    ) -> tuple[ModelStatus, str]:
        if manifest is None:
            return ModelStatus.UNAVAILABLE, "No exported manifest was found for this model."
        if not verified or served != manifest.model_version:
            return ModelStatus.UNAVAILABLE, "The app is not running the model in the manifest."
        if spec.name != CATEGORIZER:
            return ModelStatus.NOT_MONITORED, "No drift check exists for this model."
        points = (await self._repo.get_drift(scope, model_version=served)).points
        if not points:
            return ModelStatus.LIMITED_DATA, NO_DRIFT_POINTS
        status = drift_status(points)
        if status is ModelStatus.DRIFTING:
            newest = max(p.window_end for p in points)
            drifting = [
                p.feature.removesuffix("_minor").replace("_", " ")
                for p in points
                if p.window_end == newest and p.band == ALL_BANDS and p.level.value == "drift"
            ]
            return status, f"Recent data differs from training in {', '.join(drifting)}."
        if status is ModelStatus.HEALTHY:
            return status, "Recent data looks like the training data."
        return status, f"Fewer than {MIN_DRIFT_ROWS} recent transactions to compare."

    # --- history ----------------------------------------------------------------------------

    def history(self, name: str, *, limit: int) -> list[HistoryEntry]:
        return self._catalog.history(self._spec(name))[:limit]

    # --- drift ------------------------------------------------------------------------------

    def _active_evaluation(self) -> EvaluationFile | None:
        """The evaluation file of the version in the manifest (its ID survives relabelling)."""
        manifest = self._catalog.manifest(self._spec(CATEGORIZER))
        if manifest is None or not manifest.registry_version:
            return None
        return self._catalog.evaluation(manifest.registry_version)

    async def drift(self, name: str, scope: MonitoringScope) -> ModelDrift:
        spec = self._spec(name)
        evaluation = self._active_evaluation() if spec.name == CATEGORIZER else None
        reference = evaluation.reference if evaluation is not None else None
        reason: str | None = None
        if spec.name != CATEGORIZER:
            reason = NOT_CATEGORIZER
        elif reference is None:
            reason = "The trainer exported no training reference for the live version."
        points: list[DriftPoint] = []
        computed_at: datetime | None = None
        if evaluation is not None and reference is not None:
            stored = await self._repo.get_drift(scope, model_version=evaluation.model_version)
            points, computed_at = stored.points, stored.computed_at
        monitored = reason is None
        if monitored and not points:  # e.g. just promoted: earlier versions have their own points
            reason = NO_DRIFT_POINTS
        return ModelDrift(
            monitored=monitored,
            reason=reason,
            model_version=evaluation.model_version if evaluation is not None else None,
            status=drift_status(points) if monitored else ModelStatus.NOT_MONITORED,
            computed_at=computed_at,
            watch_threshold=PSI_WATCH,
            drift_threshold=PSI_DRIFT,
            min_rows=MIN_DRIFT_ROWS,
            window_days=DRIFT_WINDOW_DAYS,
            reference_source=reference.source if reference is not None else None,
            reference_rows=reference.rows if reference is not None else None,
            features=reference.features if reference is not None else {},
            points=points,
        )

    @staticmethod
    def drift_windows(today: date) -> list[tuple[date, date]]:
        """Windows ending on each of the last Sundays, then one ending today."""
        last_sunday = today - timedelta(days=today.isoweekday() % 7)
        ends = [
            last_sunday - timedelta(days=DRIFT_STEP_DAYS * k)
            for k in reversed(range(DRIFT_POINTS - 1))
        ]
        if ends[-1] != today:
            ends.append(today)
        return [(end - timedelta(days=DRIFT_WINDOW_DAYS - 1), end) for end in ends]

    async def refresh(self) -> MonitoringRun:
        """Record the live versions in ``model_versions`` and recompute recent drift, for all
        accounts together and for each demo account."""
        changed = await self._sync_model_versions()
        await self._audit_model_decisions()
        evaluation = self._active_evaluation()
        if evaluation is None or evaluation.reference is None:
            return MonitoringRun(model_versions_changed=changed, scopes=0, points=0)
        now = self._clock()
        windows = self.drift_windows(now.astimezone(UTC).date())
        scopes = [
            MonitoringScope(),
            *(MonitoringScope(user_id=u) for u in await self._repo.list_demo_account_ids()),
        ]
        written = 0
        for scope in scopes:
            samples = await self._repo.list_samples(
                scope,
                model_version=evaluation.model_version,
                since=windows[0][0],
                until=windows[-1][1],
            )
            points = measure_drift(
                samples,
                evaluation.reference,
                model_version=evaluation.model_version,
                windows=windows,
            )
            await self._repo.replace_drift(
                scope,
                model_version=evaluation.model_version,
                since=windows[0][1],
                points=points,
                computed_at=now,
            )
            written += len(points)
        return MonitoringRun(model_versions_changed=changed, scopes=len(scopes), points=written)

    async def _audit_model_decisions(self) -> None:
        """Copy the trainer's decisions into the audit log; the trainer has no database access."""
        if self._audit is None:
            return
        for entry in reversed(self._catalog.history(self._spec(CATEGORIZER))):
            action = _DECISION_ACTIONS.get(entry.decision)
            if action is None or entry.at is None:
                continue
            key = f"{entry.at.isoformat()}|{entry.event}|{entry.registry_version}"
            await self._audit.record(
                action,
                actor=AuditActor.TRAINER,
                target_type="model",
                metadata={
                    "registry_version": entry.registry_version,
                    "model_version": entry.model_version,
                    "mlflow_run_id": entry.mlflow_run_id,
                    "reason": "; ".join(entry.reasons) or None,
                },
                entry_id=uuid5(_HISTORY_NAMESPACE, key),
                at=entry.at,
            )

    async def _sync_model_versions(self) -> list[str]:
        changed: list[str] = []
        for spec in MODELS:
            manifest = self._catalog.manifest(spec)
            if manifest is None:
                continue
            name = self._registry_names[spec.name]
            active = await self._ml.get_active_model_version(name)
            metrics: dict[str, Any] = dict(manifest.metrics)
            if (
                active is not None
                and active.version == manifest.model_version
                and active.metrics == metrics
                and active.artifact_path == manifest.artifact_path
            ):
                continue
            await self._ml.promote_model_version(
                name=name,
                version=manifest.model_version,
                metrics=metrics,
                artifact_path=manifest.artifact_path,
            )
            changed.append(f"{name} {manifest.model_version}")
        return changed

    # --- accuracy on replayed rows ----------------------------------------------------------

    async def online_accuracy(self, name: str, scope: MonitoringScope) -> OnlineAccuracyReport:
        spec = self._spec(name)
        days: list[DailyAccuracy] = []
        reason: str | None = NOT_CATEGORIZER
        if spec.name == CATEGORIZER:
            days = await self._repo.list_daily_accuracy(scope)
            reason = None if days else "No replayed transactions have been categorised yet."
        bands = []
        for band in (ALL_BANDS, *CONFIDENCE_BANDS):
            rows = [d for d in days if band in (ALL_BANDS, d.band)]
            bands.append(
                BandAccuracy(band, sum(d.rows for d in rows), sum(d.correct for d in rows))
            )
        return OnlineAccuracyReport(
            available=reason is None,
            reason=reason,
            period_days=ACCURACY_PERIOD_DAYS,
            model_versions=sorted({d.model_version for d in days}),
            bands=bands if days else [],
            points=accuracy_over_time(days, period_days=ACCURACY_PERIOD_DAYS),
        )

    async def confidence(self, name: str, scope: MonitoringScope) -> ConfidenceReport:
        """Recent confidences per band: the live version's first predictions."""
        spec = self._spec(name)
        version: str | None = None
        counts: dict[tuple[str, int], int] = {}
        reason: str | None = NOT_CATEGORIZER
        if spec.name == CATEGORIZER:
            version = self._model_status().model_version
            today = self._clock().astimezone(UTC).date()
            samples = await self._repo.list_samples(
                scope,
                model_version=version,
                since=today - timedelta(days=DRIFT_POINTS * DRIFT_STEP_DAYS - 1),
                until=today,
            )
            for s in samples:
                bucket = min(int(s.confidence * CONFIDENCE_BUCKETS), CONFIDENCE_BUCKETS - 1)
                counts[(s.band, bucket)] = counts.get((s.band, bucket), 0) + 1
            reason = None if counts else "The live version has not categorised anything recently."
        return ConfidenceReport(
            available=reason is None,
            reason=reason,
            model_version=version,
            buckets=CONFIDENCE_BUCKETS,
            window_days=DRIFT_POINTS * DRIFT_STEP_DAYS,
            rows=sum(counts.values()),
            counts=[ConfidenceCount(b, i, n) for (b, i), n in sorted(counts.items())],
        )

    # --- stored predictions -----------------------------------------------------------------

    def _evaluation_for(
        self, spec: ModelSpec, version: str | None
    ) -> tuple[EvaluationFile | None, str | None, list[str]]:
        if spec.name != CATEGORIZER:
            return None, "Stored predictions exist only for the categoriser.", []
        versions = self._catalog.evaluation_versions()
        if version is not None and version not in versions:
            raise NotFoundError(
                code="MODEL_VERSION_NOT_FOUND",
                message=f"No stored predictions for registry version {version!r}.",
            )
        found = self._catalog.evaluation(version) if version else self._active_evaluation()
        reason = None if found else "The trainer exported no predictions for the live version."
        return found, reason, versions

    def calibration(self, name: str, *, version: str | None) -> CalibrationReport:
        found, reason, versions = self._evaluation_for(self._spec(name), version)
        return CalibrationReport(
            available=found is not None,
            reason=reason,
            registry_version=found.registry_version if found else None,
            model_version=found.model_version if found else None,
            versions=versions,
            splits=[
                SplitCalibration(
                    split=split,
                    used_for_calibration=split == "validation",
                    result=calibration(predictions),
                )
                for split, predictions in (found.splits.items() if found else ())
            ],
        )

    def evaluation(self, name: str, *, version: str | None, split: str) -> EvaluationReport:
        found, reason, versions = self._evaluation_for(self._spec(name), version)
        predictions = found.splits.get(split) if found else None
        if found is not None and predictions is None:
            reason = "The trainer exported no predictions for these rows."
        matrix = confusion_matrix(predictions) if predictions else []
        labels = list(predictions.labels) if predictions else []
        return EvaluationReport(
            available=predictions is not None,
            reason=reason,
            registry_version=found.registry_version if found else None,
            model_version=found.model_version if found else None,
            versions=versions,
            split=split,
            rows=predictions.rows if predictions else 0,
            correct=predictions.correct if predictions else 0,
            labels=labels,
            classes=class_metrics(labels, matrix),
            confusion=matrix,
        )
