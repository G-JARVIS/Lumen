from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from lumen_api.api.deps import get_current_user, get_ingestion_service
from lumen_api.api.schemas import ErrorResponse, ImportBatchStatusResponse
from lumen_api.domain.entities import User
from lumen_api.services.ingestion_service import IngestionService

router = APIRouter(prefix="/api/v1/imports", tags=["ingestion"])


@router.get(
    "/{batch_id}",
    response_model=ImportBatchStatusResponse,
    summary="Progress of an import batch (status, processed/total, errors)",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def get_import_batch(
    batch_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    ingestion_service: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> ImportBatchStatusResponse:
    batch = await ingestion_service.get_batch(user_id=current_user.id, batch_id=batch_id)
    return ImportBatchStatusResponse(
        id=batch.id,
        source=batch.source,
        filename=batch.filename,
        status=batch.status,
        total_rows=batch.total_rows,
        imported_rows=batch.imported_rows,
        processed_rows=batch.processed_rows,
        errors=[batch.error_message] if batch.error_message else [],
        created_at=batch.created_at,
        completed_at=batch.completed_at,
    )
