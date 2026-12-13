"""Response shapes of the Model Health endpoints (``/api/v1/admin/models``)."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from lumen_api.domain.model_monitoring import DriftLevel, ModelStatus


class _FromService(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisteredVersion(_FromService):
    """The active ``model_versions`` row."""

    version: str
    status: str
    created_at: datetime


class ModelManifestResponse(_FromService):
    manifest_sha256: str
    model_version: str
    training: str = Field(description="trained, fitted_per_user or rules")
    exported_at: datetime | None
    registry_version: str | None
    artifact_sha256: str | None
    mlflow_run_id: str | None
    git_commit: str | None
    metrics: dict[str, float]
    metrics_note: str | None
    thresholds_version: str | None
    thresholds_sha256: str | None
    thresholds: dict[str, Any]
    data_hashes: dict[str, str]


class ModelSummaryResponse(_FromService):
    name: str
    title: str
    purpose: str
    status: ModelStatus
    status_reason: str
    served_version: str | None
    manifest: ModelManifestResponse | None
    registered: RegisteredVersion | None
    trained_at: datetime | None
    trained_at_basis: str | None
    warnings: list[str]


class ModelListResponse(BaseModel):
    scope: Literal["account", "all_accounts"]
    models: list[ModelSummaryResponse]


class ModelCardResponse(_FromService):
    path: str
    intended_use: list[str]
    limitations: list[str]
    data_sources: list[str]
    simulated: list[str]


class ModelDetailResponse(_FromService):
    summary: ModelSummaryResponse
    card: ModelCardResponse | None


class GateResultResponse(_FromService):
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


class ModelHistoryEntryResponse(_FromService):
    at: datetime | None
    event: str
    decision: str
    registry_version: str | None
    model_version: str | None
    mlflow_run_id: str | None
    git_commit: str | None
    reasons: list[str]
    gate: GateResultResponse | None


class ModelHistoryResponse(BaseModel):
    name: str
    entries: list[ModelHistoryEntryResponse]


class DriftFeatureResponse(_FromService):
    """How the reference bins one feature: inner edges for a number, labels for a category."""

    edges: list[float]
    labels: list[str]


class DriftPointResponse(_FromService):
    feature: str
    band: str
    window_start: date
    window_end: date
    live_rows: int
    reference_rows: int
    psi: float
    noise_limit: float
    level: DriftLevel
    counts: list[int]


class ModelDriftResponse(_FromService):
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
    features: dict[str, DriftFeatureResponse]
    points: list[DriftPointResponse]


class AccuracyCount(BaseModel):
    band: str
    rows: int
    correct: int
    accuracy: float | None
    ci_low: float | None = Field(description="95% Wilson interval")
    ci_high: float | None


class AccuracyPeriod(AccuracyCount):
    period_start: date
    period_end: date


class OnlineAccuracyResponse(BaseModel):
    available: bool
    reason: str | None
    basis: Literal["replayed demo data"] = "replayed demo data"
    period_days: int
    model_versions: list[str]
    bands: list[AccuracyCount]
    review_band_error_rate: float | None
    points: list[AccuracyPeriod]


class ConfidenceCountResponse(_FromService):
    band: str
    bucket: int
    rows: int


class ConfidenceHistogramResponse(_FromService):
    available: bool
    reason: str | None
    model_version: str | None
    buckets: int = Field(description="Equal-width confidence buckets from 0 to 1")
    window_days: int
    rows: int
    counts: list[ConfidenceCountResponse]


class ReliabilityBinResponse(_FromService):
    lower: float
    upper: float
    rows: int
    mean_confidence: float
    accuracy: float


class SplitCalibrationResponse(BaseModel):
    split: str
    used_for_calibration: bool
    rows: int
    ece: float
    bins: list[ReliabilityBinResponse]


class CalibrationResponse(BaseModel):
    available: bool
    reason: str | None
    registry_version: str | None
    model_version: str | None
    versions: list[str]
    splits: list[SplitCalibrationResponse]


class ClassMetricsResponse(_FromService):
    label: str
    support: int
    predicted: int
    precision: float | None
    recall: float | None
    f1: float | None


class ModelEvaluationResponse(_FromService):
    available: bool
    reason: str | None
    registry_version: str | None
    model_version: str | None
    versions: list[str]
    split: str
    rows: int
    correct: int
    labels: list[str]
    classes: list[ClassMetricsResponse]
    confusion: list[list[int]] = Field(description="Rows: true label. Columns: predicted label.")
