"""Writes and reads the audit log."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from lumen_api.core.request_context import current_request_id
from lumen_api.domain.audit import (
    AuditAction,
    AuditActor,
    AuditEntry,
    MetadataValue,
    checked_metadata,
)
from lumen_api.domain.model_monitoring import MonitoringScope
from lumen_api.domain.repositories import AuditRepository

logger = logging.getLogger("lumen_api.audit")


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AuditTrail:
    def __init__(
        self, *, audit_repo: AuditRepository, clock: Callable[[], datetime] = _utc_now
    ) -> None:
        self._repo = audit_repo
        self._clock = clock

    async def record(
        self,
        action: AuditAction,
        *,
        actor: AuditActor,
        target_type: str,
        target_id: UUID | None = None,
        user_id: UUID | None = None,
        metadata: dict[str, MetadataValue | None] | None = None,
        entry_id: UUID | None = None,
        at: datetime | None = None,
    ) -> bool:
        """Add one entry for something that has already happened.

        The action is committed before this, so a failure here is logged instead of raised: an error
        response would invite the user to repeat, say, a transfer that went through.
        """
        entry = AuditEntry(
            id=entry_id or uuid4(),
            at=at or self._clock(),
            action=action.value,
            actor=actor.value,
            user_id=user_id,
            target_type=target_type,
            target_id=target_id,
            request_id=current_request_id(),
            metadata=checked_metadata(metadata or {}),
        )
        try:
            return await self._repo.add(entry)
        except Exception:
            logger.exception("Audit entry lost: %s on %s %s", action.value, target_type, target_id)
            return False

    async def list_entries(
        self,
        scope: MonitoringScope,
        *,
        actions: Sequence[str] = (),
        before: UUID | None = None,
        limit: int = 50,
    ) -> list[AuditEntry]:
        return await self._repo.list_entries(
            user_id=scope.user_id, actions=actions, before=before, limit=limit
        )
