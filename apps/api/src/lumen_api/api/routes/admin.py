from typing import Annotated

from fastapi import APIRouter, Depends, status

from lumen_api.api.deps import get_demo_service, get_model_lifecycle_service, require_admin
from lumen_api.api.schemas import (
    DemoResetRequest,
    DemoResetResponse,
    EligibleMerchantResponse,
    ErrorResponse,
    RetrainRequestResponse,
    RollbackRequest,
    TrainingTaskResponse,
)
from lumen_api.services.demo_service import DemoService
from lumen_api.services.model_lifecycle_service import ModelLifecycleService

router = APIRouter(
    prefix="/api/v1/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)


@router.post(
    "/demo/reset",
    response_model=DemoResetResponse,
    summary="Back up, then restore the demo account to its seeded state (admin, X-Admin-Token)",
    responses={409: {"model": ErrorResponse}},
)
async def reset_demo(
    payload: DemoResetRequest,
    demo_service: Annotated[DemoService, Depends(get_demo_service)],
) -> DemoResetResponse:
    result = await demo_service.seed(confirmed=payload.confirm)
    return DemoResetResponse(
        user_id=result.user_id,
        created_user=result.created_user,
        purged_rows=result.purged_rows,
        wallets=result.wallets,
        budgets=result.budgets,
        goals=result.goals,
        backup_file=result.backup.path.name if result.backup is not None else None,
    )


@router.post(
    "/ml/retrain",
    response_model=RetrainRequestResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a categoriser retrain on the trainer (K-count rule + two-check gate)",
    responses={409: {"model": ErrorResponse}},
)
async def request_retrain(
    lifecycle: Annotated[ModelLifecycleService, Depends(get_model_lifecycle_service)],
) -> RetrainRequestResponse:
    req = await lifecycle.request_retrain(requested_by="admin-api")
    return RetrainRequestResponse(
        task_id=req.task_id,
        min_corrections=req.min_corrections,
        min_merchants=req.min_merchants,
        feedback_rows=req.feedback_rows,
        eligible_merchants=[
            EligibleMerchantResponse(merchant=e.merchant, label=e.label, corrections=e.corrections)
            for e in req.eligible
        ],
    )


@router.post(
    "/ml/rollback",
    response_model=TrainingTaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a rollback of the production alias (default: the previous version)",
    responses={409: {"model": ErrorResponse}},
)
async def request_rollback(
    payload: RollbackRequest,
    lifecycle: Annotated[ModelLifecycleService, Depends(get_model_lifecycle_service)],
) -> TrainingTaskResponse:
    task_id = await lifecycle.request_rollback(to_version=payload.to_version)
    return TrainingTaskResponse(task_id=task_id, state="PENDING")


@router.get(
    "/ml/tasks/{task_id}",
    response_model=TrainingTaskResponse,
    summary="State and result of a queued training task",
)
async def training_task(
    task_id: str,
    lifecycle: Annotated[ModelLifecycleService, Depends(get_model_lifecycle_service)],
) -> TrainingTaskResponse:
    state = lifecycle.task_state(task_id)
    return TrainingTaskResponse(
        task_id=state.task_id, state=state.state, result=state.result, error=state.error
    )
