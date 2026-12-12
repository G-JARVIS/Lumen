"""Precomputed forecasts (ADR-0015): one row per user, replaced on each precompute run."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.forecasting import ForecastSnapshot, snapshot_from_parts, snapshot_payload
from lumen_api.repositories.models import ForecastSnapshotModel, UserModel


def _utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; the column stores UTC.
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class SqlAlchemyForecastSnapshotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: UUID) -> ForecastSnapshot | None:
        row = (
            await self._session.execute(
                select(ForecastSnapshotModel).where(ForecastSnapshotModel.user_id == user_id)
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return snapshot_from_parts(
            user_id=row.user_id,
            model_version=row.model_version,
            input_hash=row.input_hash,
            horizon_days=row.horizon_days,
            computed_at=_utc(row.computed_at),
            compute_ms=row.compute_ms,
            payload=dict(row.payload),
        )

    async def get_expense_version(self, user_id: UUID) -> UUID | None:
        stmt = select(UserModel.expense_version).where(UserModel.id == user_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def upsert(self, snapshot: ForecastSnapshot) -> None:
        values: dict[str, Any] = {
            "user_id": snapshot.user_id,
            "model_version": snapshot.model_version,
            "input_hash": snapshot.input_hash,
            "data_sufficiency": snapshot.data_sufficiency.value,
            "history_days": snapshot.total.history_days,
            "horizon_days": snapshot.horizon_days,
            "payload": snapshot_payload(snapshot),
            "computed_at": snapshot.computed_at,
            "compute_ms": snapshot.compute_ms,
        }
        # Two workers may finish for the same user at once: a single atomic upsert, last wins.
        # Each result is valid for the inputs it hashes, and the reader compares hashes.
        dialect = self._session.get_bind().dialect.name
        insert = pg_insert if dialect == "postgresql" else sqlite_insert
        stmt = insert(ForecastSnapshotModel).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[ForecastSnapshotModel.user_id],
            set_={k: v for k, v in values.items() if k != "user_id"},
        )
        await self._session.execute(stmt)
        await self._session.commit()
