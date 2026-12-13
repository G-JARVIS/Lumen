from collections.abc import Sequence
from datetime import UTC
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.audit import AuditEntry
from lumen_api.repositories.models import AuditLogModel


def _to_entry(m: AuditLogModel) -> AuditEntry:
    metadata = dict(m.metadata_json or {})
    actor = str(metadata.pop("actor", "user"))
    at = m.created_at if m.created_at.tzinfo is not None else m.created_at.replace(tzinfo=UTC)
    return AuditEntry(
        id=m.id,
        at=at,
        action=m.action,
        actor=actor,
        user_id=m.user_id,
        target_type=m.entity_type,
        target_id=m.entity_id,
        request_id=m.request_id,
        metadata=metadata,
    )


class SqlAlchemyAuditRepository:
    """Adds and reads entries. There is no update or delete, and the database refuses both."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entry: AuditEntry) -> bool:
        """Store the entry; False when one with this id exists already."""
        if await self._session.get(AuditLogModel, entry.id) is not None:
            return False
        self._session.add(
            AuditLogModel(
                id=entry.id,
                user_id=entry.user_id,
                action=entry.action,
                entity_type=entry.target_type,
                entity_id=entry.target_id,
                metadata_json={**entry.metadata, "actor": entry.actor},
                request_id=entry.request_id,
                created_at=entry.at,
            )
        )
        try:
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            if await self._session.get(AuditLogModel, entry.id) is not None:
                return False  # another worker stored the same entry at the same time
            raise
        return True

    async def list_entries(
        self,
        *,
        user_id: UUID | None,
        actions: Sequence[str],
        before: UUID | None,
        limit: int,
    ) -> list[AuditEntry]:
        stmt = select(AuditLogModel).order_by(
            AuditLogModel.created_at.desc(), AuditLogModel.id.desc()
        )
        if user_id is not None:
            # Models belong to no account; their decisions are already on the Model Health page.
            stmt = stmt.where(
                or_(AuditLogModel.user_id == user_id, AuditLogModel.entity_type == "model")
            )
        if actions:
            stmt = stmt.where(AuditLogModel.action.in_(actions))
        if before is not None:
            at = (
                select(AuditLogModel.created_at).where(AuditLogModel.id == before).scalar_subquery()
            )
            stmt = stmt.where(
                or_(
                    AuditLogModel.created_at < at,
                    and_(AuditLogModel.created_at == at, AuditLogModel.id < before),
                )
            )
        rows = (await self._session.execute(stmt.limit(limit))).scalars().all()
        return [_to_entry(m) for m in rows]
