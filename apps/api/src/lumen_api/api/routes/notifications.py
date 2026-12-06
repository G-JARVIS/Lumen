from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from lumen_api.api.deps import get_current_user, get_notification_service
from lumen_api.api.schemas import ErrorResponse, NotificationResponse
from lumen_api.domain.entities import User
from lumen_api.services.notification_service import NotificationService

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


@router.get(
    "",
    response_model=list[NotificationResponse],
    summary="List user notifications",
    responses={401: {"model": ErrorResponse}},
)
async def list_notifications(
    current_user: Annotated[User, Depends(get_current_user)],
    notification_service: Annotated[NotificationService, Depends(get_notification_service)],
) -> list[NotificationResponse]:
    items = await notification_service.list_notifications(user_id=current_user.id)
    return [NotificationResponse.model_validate(n) for n in items]


@router.patch(
    "/{notification_id}/read",
    response_model=NotificationResponse,
    summary="Mark a notification as read",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def mark_notification_read(
    notification_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    notification_service: Annotated[NotificationService, Depends(get_notification_service)],
) -> NotificationResponse:
    notification = await notification_service.mark_read(
        user_id=current_user.id, notification_id=notification_id
    )
    return NotificationResponse.model_validate(notification)
