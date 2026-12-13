"""Model Health, read-only: for operators (X-Admin-Token, all accounts together) and for the
signed-in demo account (its own rows). Separate from the admin router, which can change things."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query

from lumen_api.api.deps import get_model_monitoring_service, get_monitoring_scope
from lumen_api.api.model_health_schemas import (
    AccuracyCount,
    AccuracyPeriod,
    CalibrationResponse,
    ConfidenceHistogramResponse,
    ModelDetailResponse,
    ModelDriftResponse,
    ModelEvaluationResponse,
    ModelHistoryEntryResponse,
    ModelHistoryResponse,
    ModelListResponse,
    ModelSummaryResponse,
    OnlineAccuracyResponse,
    ReliabilityBinResponse,
    SplitCalibrationResponse,
)
from lumen_api.api.schemas import ErrorResponse
from lumen_api.domain.model_monitoring import MonitoringScope, wilson_interval
from lumen_api.services.model_monitoring_service import ModelMonitoringService

router = APIRouter(
    prefix="/api/v1/admin/models",
    tags=["model-health"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)

Scope = Annotated[MonitoringScope, Depends(get_monitoring_scope)]
Service = Annotated[ModelMonitoringService, Depends(get_model_monitoring_service)]
ModelName = Annotated[str, Path(max_length=40, description="categorizer, forecaster, …")]
RegistryVersion = Annotated[
    str | None,
    Query(pattern=r"^[0-9]{1,9}$", description="Registry version (default: live)"),
]


def _count(band: str, rows: int, correct: int) -> AccuracyCount:
    low, high = wilson_interval(correct, rows) or (None, None)
    return AccuracyCount(
        band=band,
        rows=rows,
        correct=correct,
        accuracy=correct / rows if rows else None,
        ci_low=low,
        ci_high=high,
    )


@router.get("", response_model=ModelListResponse, summary="Every model: live version and status")
async def list_models(scope: Scope, service: Service) -> ModelListResponse:
    models = await service.list_models(scope)
    return ModelListResponse(
        scope="account" if scope.user_id is not None else "all_accounts",
        models=[ModelSummaryResponse.model_validate(m) for m in models],
    )


@router.get("/{name}", response_model=ModelDetailResponse, summary="One model and its model card")
async def get_model(name: ModelName, scope: Scope, service: Service) -> ModelDetailResponse:
    return ModelDetailResponse.model_validate(await service.get_model(name, scope))


@router.get(
    "/{name}/history",
    response_model=ModelHistoryResponse,
    summary="Versions, promote/reject decisions and gate metrics, newest first",
)
async def get_history(
    name: ModelName,
    _scope: Scope,
    service: Service,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ModelHistoryResponse:
    return ModelHistoryResponse(
        name=name,
        entries=[
            ModelHistoryEntryResponse.model_validate(e) for e in service.history(name, limit=limit)
        ],
    )


@router.get(
    "/{name}/drift",
    response_model=ModelDriftResponse,
    summary="Population stability index against the training reference, over time",
)
async def get_drift(name: ModelName, scope: Scope, service: Service) -> ModelDriftResponse:
    return ModelDriftResponse.model_validate(await service.drift(name, scope))


@router.get(
    "/{name}/online-accuracy",
    response_model=OnlineAccuracyResponse,
    summary="Accuracy per confidence band over time, on replayed demo data",
)
async def get_online_accuracy(
    name: ModelName, scope: Scope, service: Service
) -> OnlineAccuracyResponse:
    report = await service.online_accuracy(name, scope)
    bands = [_count(b.band, b.rows, b.correct) for b in report.bands]
    review = next((b.accuracy for b in bands if b.band == "review"), None)
    return OnlineAccuracyResponse(
        available=report.available,
        reason=report.reason,
        period_days=report.period_days,
        model_versions=report.model_versions,
        bands=bands,
        review_band_error_rate=1 - review if review is not None else None,
        points=[
            AccuracyPeriod(
                **_count(p.band, p.rows, p.correct).model_dump(),
                period_start=p.period_start,
                period_end=p.period_end,
            )
            for p in report.points
        ],
    )


@router.get(
    "/{name}/confidence",
    response_model=ConfidenceHistogramResponse,
    summary="Recent prediction confidences per band",
)
async def get_confidence(
    name: ModelName, scope: Scope, service: Service
) -> ConfidenceHistogramResponse:
    return ConfidenceHistogramResponse.model_validate(await service.confidence(name, scope))


@router.get(
    "/{name}/calibration",
    response_model=CalibrationResponse,
    summary="Reliability curve and calibration error from stored predictions",
)
async def get_calibration(
    name: ModelName, _scope: Scope, service: Service, version: RegistryVersion = None
) -> CalibrationResponse:
    report = service.calibration(name, version=version)
    return CalibrationResponse(
        available=report.available,
        reason=report.reason,
        registry_version=report.registry_version,
        model_version=report.model_version,
        versions=report.versions,
        splits=[
            SplitCalibrationResponse(
                split=s.split,
                used_for_calibration=s.used_for_calibration,
                rows=s.result.rows,
                ece=s.result.ece,
                bins=[ReliabilityBinResponse.model_validate(b) for b in s.result.bins],
            )
            for s in report.splits
        ],
    )


@router.get(
    "/{name}/evaluation",
    response_model=ModelEvaluationResponse,
    summary="Per-class precision and recall, and the confusion matrix, from stored predictions",
)
async def get_evaluation(
    name: ModelName,
    _scope: Scope,
    service: Service,
    version: RegistryVersion = None,
    split: Literal["validation", "final_test"] = "final_test",
) -> ModelEvaluationResponse:
    return ModelEvaluationResponse.model_validate(
        service.evaluation(name, version=version, split=split)
    )
