from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select, update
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
        processed_rows=model.processed_rows,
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
        completed_at: datetime,
        imported_rows: int | None = None,
        processed_rows: int | None = None,
    ) -> ImportBatch | None:
        model = await self._get_model(user_id, batch_id)
        if model is None:
            return None
        model.status = ImportBatchStatus.COMPLETED.value
        if imported_rows is not None:
            model.imported_rows = imported_rows
        model.processed_rows = processed_rows if processed_rows is not None else model.imported_rows
        model.completed_at = completed_at
        model.lease_owner = None
        model.lease_expires_at = None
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
        model = await self._get_model(user_id, batch_id)
        if model is None:
            return None
        model.status = ImportBatchStatus.FAILED.value
        model.error_message = error_message[:2000]
        model.completed_at = completed_at
        model.lease_owner = None
        model.lease_expires_at = None
        await self._session.commit()
        await self._session.refresh(model)
        return _to_import_batch(model)

    async def _get_model(self, user_id: UUID, batch_id: UUID) -> ImportBatchModel | None:
        stmt = select(ImportBatchModel).where(
            ImportBatchModel.id == batch_id,
            ImportBatchModel.user_id == user_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def mark_imported(
        self, *, user_id: UUID, batch_id: UUID, imported_rows: int
    ) -> ImportBatch | None:
        """Rows are stored; categorisation and analysis are still to run."""
        model = await self._get_model(user_id, batch_id)
        if model is None:
            return None
        model.status = ImportBatchStatus.PROCESSING.value
        model.imported_rows = imported_rows
        model.processed_rows = 0
        await self._session.commit()
        await self._session.refresh(model)
        return _to_import_batch(model)

    async def try_claim(
        self,
        *,
        user_id: UUID,
        batch_id: UUID,
        owner: str,
        now: datetime,
        lease_until: datetime,
    ) -> bool:
        """Atomically take (or renew) the processing lease of an unfinished batch.

        Succeeds when the batch is processing and its lease is free, expired or already ours.
        One conditional UPDATE, so two workers can never both hold it.
        """
        stmt = (
            update(ImportBatchModel)
            .where(
                ImportBatchModel.id == batch_id,
                ImportBatchModel.user_id == user_id,
                ImportBatchModel.status == ImportBatchStatus.PROCESSING.value,
                or_(
                    ImportBatchModel.lease_owner.is_(None),
                    ImportBatchModel.lease_owner == owner,
                    ImportBatchModel.lease_expires_at.is_(None),
                    ImportBatchModel.lease_expires_at < now,
                ),
            )
            .values(lease_owner=owner, lease_expires_at=lease_until)
            .execution_options(synchronize_session=False)
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return int(getattr(result, "rowcount", 0) or 0) == 1

    async def update_progress(
        self,
        *,
        user_id: UUID,
        batch_id: UUID,
        owner: str,
        processed_rows: int,
        lease_until: datetime,
    ) -> bool:
        """Record progress and extend the lease; False if the lease is no longer ours."""
        stmt = (
            update(ImportBatchModel)
            .where(
                ImportBatchModel.id == batch_id,
                ImportBatchModel.user_id == user_id,
                ImportBatchModel.status == ImportBatchStatus.PROCESSING.value,
                ImportBatchModel.lease_owner == owner,
            )
            .values(processed_rows=processed_rows, lease_expires_at=lease_until)
            .execution_options(synchronize_session=False)
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return int(getattr(result, "rowcount", 0) or 0) == 1

    async def list_unfinished(self, *, limit: int = 100) -> list[ImportBatch]:
        """System-wide (worker start-up sweep): batches still processing, oldest first."""
        stmt = (
            select(ImportBatchModel)
            .where(ImportBatchModel.status == ImportBatchStatus.PROCESSING.value)
            .order_by(ImportBatchModel.created_at.asc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [_to_import_batch(m) for m in result.scalars().all()]

    async def get_for_user(self, user_id: UUID, batch_id: UUID) -> ImportBatch | None:
        stmt = select(ImportBatchModel).where(
            ImportBatchModel.id == batch_id,
            ImportBatchModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_import_batch(model) if model is not None else None

    async def list_for_user(self, user_id: UUID, *, limit: int = 20) -> list[ImportBatch]:
        stmt = (
            select(ImportBatchModel)
            .where(ImportBatchModel.user_id == user_id)
            .order_by(ImportBatchModel.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [_to_import_batch(m) for m in result.scalars().all()]
