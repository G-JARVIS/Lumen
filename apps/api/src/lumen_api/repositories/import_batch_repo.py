from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import (
    ImportBatch,
    ImportBatchStatus,
    TransactionSource,
)
from lumen_api.repositories.models import ImportBatchModel


def _to_import_batch(model: ImportBatchModel) -> ImportBatch:
    return ImportBatch(
        id=model.id,
        user_id=model.user_id,
        source=TransactionSource(model.source),
        filename=model.filename,
        status=ImportBatchStatus(model.status),
        total_rows=model.total_rows,
        imported_rows=model.imported_rows,
        error_message=model.error_message,
        created_at=model.created_at,
        completed_at=model.completed_at,
    )


class SqlAlchemyImportBatchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        source: TransactionSource,
        filename: str | None,
        total_rows: int,
    ) -> ImportBatch:
        model = ImportBatchModel(
            user_id=user_id,
            source=source.value,
            filename=filename,
            status=ImportBatchStatus.PROCESSING.value,
            total_rows=total_rows,
            imported_rows=0,
            created_at=datetime.now(UTC),
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_import_batch(model)

    async def mark_completed(
        self,
        *,
        user_id: UUID,
        batch_id: UUID,
        imported_rows: int,
        completed_at: datetime,
    ) -> ImportBatch | None:
        stmt = select(ImportBatchModel).where(
            ImportBatchModel.id == batch_id,
            ImportBatchModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None
        model.status = ImportBatchStatus.COMPLETED.value
        model.imported_rows = imported_rows
        model.completed_at = completed_at
        await self._session.commit()
        await self._session.refresh(model)
        return _to_import_batch(model)

    async def mark_failed(
        self,
        *,
        user_id: UUID,
        batch_id: UUID,
        error_message: str,
        completed_at: datetime,
    ) -> ImportBatch | None:
        stmt = select(ImportBatchModel).where(
            ImportBatchModel.id == batch_id,
            ImportBatchModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None
        model.status = ImportBatchStatus.FAILED.value
        model.error_message = error_message
        model.completed_at = completed_at
        await self._session.commit()
        await self._session.refresh(model)
        return _to_import_batch(model)

    async def get_for_user(self, user_id: UUID, batch_id: UUID) -> ImportBatch | None:
        stmt = select(ImportBatchModel).where(
            ImportBatchModel.id == batch_id,
            ImportBatchModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_import_batch(model) if model is not None else None

    async def list_for_user(
        self, user_id: UUID, *, limit: int = 20
    ) -> list[ImportBatch]:
        stmt = (
            select(ImportBatchModel)
            .where(ImportBatchModel.user_id == user_id)
            .order_by(ImportBatchModel.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [_to_import_batch(m) for m in result.scalars().all()]
