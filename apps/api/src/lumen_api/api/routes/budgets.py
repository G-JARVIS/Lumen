from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from lumen_api.api.deps import get_budget_service, get_current_user
from lumen_api.api.schemas import (
    BudgetCreateRequest,
    BudgetStatusResponse,
    BudgetUpdateRequest,
    ErrorResponse,
)
from lumen_api.domain.entities import User
from lumen_api.services.budget_service import BudgetService

router = APIRouter(prefix="/api/v1/budgets", tags=["budgets"])


@router.get(
    "",
    response_model=list[BudgetStatusResponse],
    summary="List monthly budgets with spent, rollover, and threshold alert status",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def list_budgets(
    current_user: Annotated[User, Depends(get_current_user)],
    budget_service: Annotated[BudgetService, Depends(get_budget_service)],
    month: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> list[BudgetStatusResponse]:
    budgets = await budget_service.list_budgets(user_id=current_user.id, month=month)
    return [BudgetStatusResponse.model_validate(b) for b in budgets]


@router.post(
    "",
    response_model=BudgetStatusResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a monthly category budget",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def create_budget(
    payload: BudgetCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    budget_service: Annotated[BudgetService, Depends(get_budget_service)],
) -> BudgetStatusResponse:
    budget = await budget_service.create_budget(
        user_id=current_user.id,
        category_id=payload.category_id,
        month=payload.month,
        amount_minor=payload.amount_minor,
        rollover_enabled=payload.rollover_enabled,
    )
    return BudgetStatusResponse.model_validate(budget)


@router.get(
    "/{budget_id}",
    response_model=BudgetStatusResponse,
    summary="Get a budget and its current month status",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def get_budget(
    budget_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    budget_service: Annotated[BudgetService, Depends(get_budget_service)],
) -> BudgetStatusResponse:
    budget = await budget_service.get_budget(user_id=current_user.id, budget_id=budget_id)
    return BudgetStatusResponse.model_validate(budget)


@router.patch(
    "/{budget_id}",
    response_model=BudgetStatusResponse,
    summary="Update a budget's amount or rollover setting",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def update_budget(
    budget_id: UUID,
    payload: BudgetUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    budget_service: Annotated[BudgetService, Depends(get_budget_service)],
) -> BudgetStatusResponse:
    budget = await budget_service.update_budget(
        user_id=current_user.id,
        budget_id=budget_id,
        amount_minor=payload.amount_minor,
        rollover_enabled=payload.rollover_enabled,
    )
    return BudgetStatusResponse.model_validate(budget)


@router.delete(
    "/{budget_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a budget",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def delete_budget(
    budget_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    budget_service: Annotated[BudgetService, Depends(get_budget_service)],
) -> Response:
    await budget_service.delete_budget(user_id=current_user.id, budget_id=budget_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
