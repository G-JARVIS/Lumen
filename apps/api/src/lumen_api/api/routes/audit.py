"""The audit log, read-only: there is no way to change or remove an entry through the API."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from lumen_api.api.deps import get_audit_trail, get_monitoring_scope
from lumen_api.api.schemas import ErrorResponse
from lumen_api.domain.audit import AuditAction
from lumen_api.domain.model_monitoring import MonitoringScope
from lumen_api.services.audit_service import AuditTrail

router = APIRouter(prefix="/api/v1/admin/audit", tags=["audit"])


class AuditEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    at: datetime
    action: str
    actor: str
    user_id: UUID | None
    target_type: str
    target_id: UUID | None
    request_id: str | None
    metadata: dict[str, str | int]


class AuditLogResponse(BaseModel):
    entries: list[AuditEntryResponse]
    #: Pass as ``before`` to get the next page; null on the last one.
    next_before: UUID | None


@router.get(
    "",
    response_model=AuditLogResponse,
    summary="Audit entries, newest first (all accounts with X-Admin-Token, else the demo's own)",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
async def list_audit_entries(
    scope: Annotated[MonitoringScope, Depends(get_monitoring_scope)],
    audit: Annotated[AuditTrail, Depends(get_audit_trail)],
    action: Annotated[list[AuditAction] | None, Query()] = None,
    before: Annotated[UUID | None, Query(description="Only entries older than this one")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditLogResponse:
    entries = await audit.list_entries(scope, actions=action or (), before=before, limit=limit)
    return AuditLogResponse(
        entries=[AuditEntryResponse.model_validate(e) for e in entries],
        next_before=entries[-1].id if len(entries) == limit else None,
    )
