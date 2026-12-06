from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from lumen_api.api.deps import get_current_user, get_goal_service
from lumen_api.api.schemas import (
    ErrorResponse,
    GoalContributionCreateRequest,
    GoalContributionResponse,
    GoalCreateRequest,
    GoalResponse,
    GoalUpdateRequest,
)
from lumen_api.domain.entities import User
from lumen_api.services.goal_service import GoalService

router = APIRouter(prefix="/api/v1/goals", tags=["goals"])


@router.get(
    "",
    response_model=list[GoalResponse],
    summary="List savings goals with progress",
    responses={401: {"model": ErrorResponse}},
)
async def list_goals(
    current_user: Annotated[User, Depends(get_current_user)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> list[GoalResponse]:
    goals = await goal_service.list_goals(user_id=current_user.id)
    return [GoalResponse.model_validate(g) for g in goals]


@router.post(
    "",
    response_model=GoalResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a savings goal",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def create_goal(
    payload: GoalCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> GoalResponse:
    goal = await goal_service.create_goal(
        user_id=current_user.id,
        name=payload.name,
        target_amount_minor=payload.target_amount_minor,
        target_date=payload.target_date,
    )
    return GoalResponse.model_validate(goal)


@router.get(
    "/{goal_id}",
    response_model=GoalResponse,
    summary="Get a savings goal with progress",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def get_goal(
    goal_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> GoalResponse:
    goal = await goal_service.get_goal(user_id=current_user.id, goal_id=goal_id)
    return GoalResponse.model_validate(goal)


@router.patch(
    "/{goal_id}",
    response_model=GoalResponse,
    summary="Update a savings goal",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def update_goal(
    goal_id: UUID,
    payload: GoalUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> GoalResponse:
    goal = await goal_service.update_goal(
        user_id=current_user.id,
        goal_id=goal_id,
        name=payload.name,
        target_amount_minor=payload.target_amount_minor,
        target_date=payload.target_date,
        clear_target_date=payload.clear_target_date,
        status=payload.status,
    )
    return GoalResponse.model_validate(goal)


@router.delete(
    "/{goal_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a savings goal",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def delete_goal(
    goal_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> Response:
    await goal_service.delete_goal(user_id=current_user.id, goal_id=goal_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{goal_id}/contributions",
    response_model=list[GoalContributionResponse],
    summary="List contributions for a goal",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def list_goal_contributions(
    goal_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> list[GoalContributionResponse]:
    contributions = await goal_service.list_contributions(user_id=current_user.id, goal_id=goal_id)
    return [GoalContributionResponse.model_validate(c) for c in contributions]


@router.post(
    "/{goal_id}/contributions",
    response_model=GoalContributionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a wallet-linked contribution to a goal",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def add_goal_contribution(
    goal_id: UUID,
    payload: GoalContributionCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> GoalContributionResponse:
    contribution = await goal_service.add_contribution(
        user_id=current_user.id,
        goal_id=goal_id,
        wallet_id=payload.wallet_id,
        amount_minor=payload.amount_minor,
        contributed_at=payload.contributed_at,
        note=payload.note,
    )
    return GoalContributionResponse.model_validate(contribution)


@router.delete(
    "/{goal_id}/contributions/{contribution_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a goal contribution",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def delete_goal_contribution(
    goal_id: UUID,
    contribution_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> Response:
    await goal_service.delete_contribution(
        user_id=current_user.id, goal_id=goal_id, contribution_id=contribution_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
