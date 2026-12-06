from datetime import UTC, datetime
from uuid import UUID

from lumen_api.domain.entities import Notification
from lumen_api.domain.errors import NotFoundError
from lumen_api.domain.repositories import NotificationRepository


class NotificationService:
    """Application service for user notifications."""

    def __init__(self, *, notification_repo: NotificationRepository) -> None:
        self._notifications = notification_repo

    async def list_notifications(self, *, user_id: UUID) -> list[Notification]:
        return await self._notifications.list_for_user(user_id)

    async def mark_read(self, *, user_id: UUID, notification_id: UUID) -> Notification:
        notification = await self._notifications.mark_read(
            user_id, notification_id, read_at=datetime.now(UTC)
        )
        if notification is None:
            raise NotFoundError(
                code="NOTIFICATION_NOT_FOUND",
                message="Notification not found.",
            )
        return notification
