from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from lumen_api.api.deps import get_current_user, get_insight_service
from lumen_api.api.schemas import (
    ErrorResponse,
    InsightFeedbackRequest,
    InsightFeedbackResponse,
    InsightResponse,
    RecurringCandidateResponse,
)
from lumen_api.domain.entities import User
from lumen_api.services.insight_service import InsightService

router = APIRouter(prefix="/api/v1", tags=["insights"])


@router.get(
    "/insights",
    response_model=list[InsightResponse],
    status_code=status.HTTP_200_OK,
    summary="List anomaly and financial insights for the current user",
    responses={401: {"model": ErrorResponse}},
)
async def list_insights(
    current_user: Annotated[User, Depends(get_current_user)],
    insight_service: Annotated[InsightService, Depends(get_insight_service)],
    type: Annotated[str | None, Query(max_length=64)] = None,
    status_filter: Annotated[str | None, Query(alias="status", max_length=24)] = None,
    severity: Annotated[str | None, Query(max_length=16)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[InsightResponse]:
    items = await insight_service.list_insights(
        user_id=current_user.id,
        insight_type=type,
        status=status_filter,
        severity=severity,
        limit=limit,
    )
    return [InsightResponse.model_validate(item) for item in items]


@router.post(
    "/insights/{insight_id}/feedback",
    response_model=InsightFeedbackResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit feedback on an insight (correct | not_useful | dismiss)",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def submit_insight_feedback(
    insight_id: UUID,
    payload: InsightFeedbackRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    insight_service: Annotated[InsightService, Depends(get_insight_service)],
) -> InsightFeedbackResponse:
    record = await insight_service.submit_feedback(
        user_id=current_user.id,
        insight_id=insight_id,
        feedback=payload.feedback,
    )
    return InsightFeedbackResponse(
        insight=InsightResponse.model_validate(record.insight),
        feedback_id=record.feedback.id,
        feedback=record.feedback.feedback,
        updated_weight_multiplier=record.weight_multiplier,
        created=record.created,
    )


@router.get(
    "/recurring/detected",
    response_model=list[RecurringCandidateResponse],
    status_code=status.HTTP_200_OK,
    summary="List detected recurring payments and subscriptions",
    responses={401: {"model": ErrorResponse}},
)
async def list_detected_recurring(
    current_user: Annotated[User, Depends(get_current_user)],
    insight_service: Annotated[InsightService, Depends(get_insight_service)],
    status_filter: Annotated[str | None, Query(alias="status", max_length=24)] = None,
) -> list[RecurringCandidateResponse]:
    items = await insight_service.list_recurring_detected(
        user_id=current_user.id,
        status=status_filter,
    )
    return [RecurringCandidateResponse.model_validate(item) for item in items]


@router.post(
    "/recurring/{candidate_id}/confirm",
    response_model=RecurringCandidateResponse,
    status_code=status.HTTP_200_OK,
    summary="Confirm a detected recurring payment candidate",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def confirm_recurring(
    candidate_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    insight_service: Annotated[InsightService, Depends(get_insight_service)],
) -> RecurringCandidateResponse:
    item = await insight_service.confirm_recurring(
        user_id=current_user.id,
        candidate_id=candidate_id,
    )
    return RecurringCandidateResponse.model_validate(item)


@router.post(
    "/recurring/{candidate_id}/reject",
    response_model=RecurringCandidateResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject a detected recurring payment candidate so it is not suggested again",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def reject_recurring(
    candidate_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    insight_service: Annotated[InsightService, Depends(get_insight_service)],
) -> RecurringCandidateResponse:
    item = await insight_service.reject_recurring(
        user_id=current_user.id,
        candidate_id=candidate_id,
    )
    return RecurringCandidateResponse.model_validate(item)
