from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from lumen_api.api.deps import (
    get_current_user,
    get_forecast_service,
    get_ml_service,
    get_model_lifecycle_service,
)
from lumen_api.api.schemas import (
    BudgetRiskItemResponse,
    CategoryForecastResponse,
    EligibleMerchantResponse,
    ErrorResponse,
    ForecastDayResponse,
    LoadedModelInfo,
    MlBudgetRiskResponse,
    MlCategorizeRequest,
    MlCategorizeResponse,
    MlFeedbackRequest,
    MlFeedbackResponse,
    MlFeedbackUndoResponse,
    MlForecastResponse,
    MlReviewQueueItemResponse,
    MlReviewQueueResponse,
    ModelHealthResponse,
    ReplayAccuracyBand,
)
from lumen_api.domain.entities import User
from lumen_api.services.forecast_service import ForecastService
from lumen_api.services.ml_service import MlService
from lumen_api.services.model_lifecycle_service import ModelLifecycleService

router = APIRouter(prefix="/api/v1/ml", tags=["ml"])


@router.post(
    "/categorize",
    response_model=MlCategorizeResponse,
    status_code=status.HTTP_200_OK,
    summary="Synchronously suggest a category for a transaction while typing",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def categorize_live(
    payload: MlCategorizeRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    ml_service: Annotated[MlService, Depends(get_ml_service)],
) -> MlCategorizeResponse:
    result = await ml_service.predict_live(
        user_id=current_user.id,
        merchant_raw=payload.merchant_raw,
        description=payload.description,
        amount_minor=payload.amount_minor,
        txn_type=payload.type,
    )
    return MlCategorizeResponse(
        merchant_norm=result.merchant_norm,
        predicted_label=result.predicted_label,
        category_id=result.category_id,
        confidence=result.confidence,
        margin=result.margin,
        band=result.band.value,
        needs_review=result.needs_review,
        is_ambiguous=result.is_ambiguous,
        unseen_score=result.unseen_score,
        model_name=result.model_name,
        model_version=result.model_version,
        explanation=result.explanation,
        source=result.source,
    )


@router.post(
    "/feedback",
    response_model=MlFeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit user category correction and store per-user merchant override",
    description=(
        "Idempotent per answer: repeating the latest answer for a transaction returns the "
        "existing feedback with HTTP 200 and created=false."
    ),
    responses={
        200: {"model": MlFeedbackResponse, "description": "Repeat of the latest answer"},
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def submit_ml_feedback(
    payload: MlFeedbackRequest,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    ml_service: Annotated[MlService, Depends(get_ml_service)],
) -> MlFeedbackResponse:
    result = await ml_service.submit_feedback(
        user_id=current_user.id,
        transaction_id=payload.transaction_id,
        prediction_id=payload.prediction_id,
        category_id=payload.category_id,
        user_label=payload.user_label,
    )
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return MlFeedbackResponse(
        feedback_id=result.feedback.id,
        transaction_id=result.feedback.txn_id,
        prediction_id=result.feedback.prediction_id,
        user_label=result.feedback.user_label,
        category_id=result.category_id,
        merchant_norm=result.merchant_norm,
        override_saved=result.override_saved,
        seen_merchant_saved=result.seen_merchant_saved,
        created=result.created,
    )


@router.post(
    "/feedback/{feedback_id}/undo",
    response_model=MlFeedbackUndoResponse,
    status_code=status.HTTP_200_OK,
    summary="Undo a category answer: restore the transaction and merchant rule it changed",
    description=(
        "Idempotent: undoing an already-undone answer returns the same result. Only the latest "
        "answer on a transaction can be undone (409 FEEDBACK_SUPERSEDED otherwise). Undone "
        "answers are kept for audit and excluded from retraining."
    ),
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
async def undo_ml_feedback(
    feedback_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    ml_service: Annotated[MlService, Depends(get_ml_service)],
) -> MlFeedbackUndoResponse:
    result = await ml_service.undo_feedback(user_id=current_user.id, feedback_id=feedback_id)
    fb = result.feedback
    if fb is None or fb.undone_at is None:  # the service maps every other outcome to an error
        raise RuntimeError(f"undo returned {result.status} without an undone feedback row")
    return MlFeedbackUndoResponse(
        feedback_id=fb.id,
        transaction_id=fb.txn_id,
        category_id=result.category_id,
        needs_review=bool(result.needs_review),
        undone_at=fb.undone_at,
    )


@router.get(
    "/review-queue",
    response_model=MlReviewQueueResponse,
    status_code=status.HTTP_200_OK,
    summary="List low-confidence / needs-review predictions ranked by uncertainty",
    responses={401: {"model": ErrorResponse}},
)
async def get_review_queue(
    current_user: Annotated[User, Depends(get_current_user)],
    ml_service: Annotated[MlService, Depends(get_ml_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MlReviewQueueResponse:
    items, total = await ml_service.get_review_queue(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return MlReviewQueueResponse(
        items=[MlReviewQueueItemResponse.model_validate(item) for item in items],
        total=total,
    )


@router.get(
    "/forecast",
    response_model=MlForecastResponse,
    status_code=status.HTTP_200_OK,
    summary="Stored total and per-category spending forecast (P10/P50/P90); never fits a model",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def get_spending_forecast(
    current_user: Annotated[User, Depends(get_current_user)],
    forecast_service: Annotated[ForecastService, Depends(get_forecast_service)],
    horizon: Annotated[int, Query(ge=1, le=90)] = 30,
) -> MlForecastResponse:
    result = await forecast_service.get_forecast(
        user_id=current_user.id,
        horizon=horizon,
    )
    return MlForecastResponse(
        horizon=result.horizon,
        history_days=result.history_days,
        low_data_confidence=result.low_data_confidence,
        model_name=result.model_name,
        total_point_minor=result.total_point_minor,
        total_p10_minor=result.total_p10_minor,
        total_p50_minor=result.total_p50_minor,
        total_p90_minor=result.total_p90_minor,
        daily=[ForecastDayResponse.model_validate(d) for d in result.daily],
        by_category=[CategoryForecastResponse.model_validate(c) for c in result.by_category],
        cached=result.cached,
        status=result.status.value,
        data_sufficiency=result.data_sufficiency.value,
        model_version=result.model_version,
        input_hash=result.input_hash,
        computed_at=result.computed_at,
        refresh_queued=result.refresh_queued,
    )


@router.get(
    "/budget-risk",
    response_model=MlBudgetRiskResponse,
    status_code=status.HTTP_200_OK,
    summary="Monte Carlo budget risk over the stored category forecasts; never fits a model",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def get_budget_risk(
    current_user: Annotated[User, Depends(get_current_user)],
    forecast_service: Annotated[ForecastService, Depends(get_forecast_service)],
    month: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> MlBudgetRiskResponse:
    result = await forecast_service.get_budget_risk(
        user_id=current_user.id,
        month=month,
    )
    return MlBudgetRiskResponse(
        month=result.month,
        items=[BudgetRiskItemResponse.model_validate(item) for item in result.items],
        cached=result.cached,
        status=result.status.value,
        model_version=result.model_version,
        input_hash=result.input_hash,
        computed_at=result.computed_at,
        refresh_queued=result.refresh_queued,
    )


@router.get(
    "/model-health",
    response_model=ModelHealthResponse,
    summary="Served model version, retrain state and your own band mix and online accuracy",
    responses={401: {"model": ErrorResponse}},
)
async def model_health(
    current_user: Annotated[User, Depends(get_current_user)],
    lifecycle: Annotated[ModelLifecycleService, Depends(get_model_lifecycle_service)],
) -> ModelHealthResponse:
    health = await lifecycle.model_health(current_user)
    loaded = health.loaded
    predictions = sum(health.predictions_by_band.values())
    return ModelHealthResponse(
        loaded=LoadedModelInfo(
            source=loaded.source,
            model_name=loaded.model_name,
            model_version=loaded.model_version,
            registry_version=loaded.registry_version,
            artifact_sha256=loaded.artifact_sha256,
            mlflow_run_id=loaded.mlflow_run_id,
            error=loaded.error,
            warning=loaded.warning,
            loaded_at=loaded.loaded_at,
            metrics=loaded.metrics,
        ),
        min_corrections=health.min_corrections,
        min_merchants=health.min_merchants,
        eligible_merchants=[
            EligibleMerchantResponse(merchant=e.merchant, label=e.label, corrections=e.corrections)
            for e in health.eligible
        ],
        corrections=health.corrections,
        predictions_by_band=health.predictions_by_band,
        correction_rate=round(health.corrections / predictions, 4) if predictions else None,
        labelled_replay_rows=health.labelled_replay_rows,
        online_accuracy=[
            ReplayAccuracyBand(
                model_version=r.model_version,
                band=r.band,
                rows=r.rows,
                correct=r.correct,
                accuracy=round(r.correct / r.rows, 4) if r.rows else None,
            )
            for r in health.online_accuracy
        ],
        retrain_history=health.history,
    )
