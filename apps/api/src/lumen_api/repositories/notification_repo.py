from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import Notification
from lumen_api.repositories.models import NotificationModel


def _to_notification(model: NotificationModel) -> Notification:
    return Notification(
        id=model.id,
        user_id=model.user_id,
        type=model.type,
        title=model.title,
        body=model.body,
        reference_key=model.reference_key,
        is_read=model.is_read,
        read_at=model.read_at,
        created_at=model.created_at,
    )


class SqlAlchemyNotificationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_user(self, user_id: UUID) -> list[Notification]:
        stmt = (
            select(NotificationModel)
            .where(NotificationModel.user_id == user_id)
            .order_by(NotificationModel.created_at.desc())
        )
        result = await self._session.execute(stmt)
        return [_to_notification(row) for row in result.scalars().all()]

    async def exists_by_reference_key(self, user_id: UUID, reference_key: str) -> bool:
        stmt = select(NotificationModel.id).where(
            NotificationModel.user_id == user_id,
            NotificationModel.reference_key == reference_key,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        notification_type: str,
        title: str,
        body: str,
        reference_key: str | None = None,
    ) -> Notification:
        model = NotificationModel(
            user_id=user_id,
            type=notification_type,
            title=title,
            body=body,
            reference_key=reference_key,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_notification(model)

    async def mark_read(
        self, user_id: UUID, notification_id: UUID, *, read_at: datetime
    ) -> Notification | None:
        stmt = select(NotificationModel).where(
            NotificationModel.id == notification_id,
            NotificationModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None
        model.is_read = True
        model.read_at = read_at
        await self._session.commit()
        await self._session.refresh(model)
        return _to_notification(model)
