"""Hidden replay labels and paced live-stream state (see ml/data/replay.py)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import ReplayAccuracyRow, ReplayLabelWrite, ReplayStream
from lumen_api.repositories.models import MlPredictionModel, ReplayLabelModel, ReplayStreamModel


def _stream(m: ReplayStreamModel) -> ReplayStream:
    return ReplayStream(
        user_id=m.user_id,
        seed=m.seed,
        rows_per_minute=m.rows_per_minute,
        total_rows=m.total_rows,
        cursor=m.cursor,
        active=m.active,
        started_at=m.started_at,
        updated_at=m.updated_at,
    )


class SqlAlchemyReplayRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_labels(self, *, user_id: UUID, labels: Sequence[ReplayLabelWrite]) -> int:
        if not labels:
            return 0
        now = datetime.now(UTC)
        self._session.add_all(
            ReplayLabelModel(
                user_id=user_id,
                transaction_id=lbl.transaction_id,
                row_key=lbl.row_key,
                split=lbl.split,
                source_dataset=lbl.source_dataset,
                true_label=lbl.true_label,
                created_at=now,
            )
            for lbl in labels
        )
        await self._session.commit()
        return len(labels)

    async def count_labels(self, user_id: UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(ReplayLabelModel)
            .where(ReplayLabelModel.user_id == user_id)
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def accuracy_by_version_and_band(self, user_id: UUID) -> list[ReplayAccuracyRow]:
        """Score each replayed row's FIRST prediction (the one made online, before any review)
        against its hidden label."""
        first = (
            select(
                MlPredictionModel.txn_id.label("txn_id"),
                func.min(MlPredictionModel.created_at).label("first_at"),
            )
            .where(MlPredictionModel.user_id == user_id)
            .group_by(MlPredictionModel.txn_id)
            .subquery()
        )
        correct = func.sum(
            case((MlPredictionModel.predicted_label == ReplayLabelModel.true_label, 1), else_=0)
        )
        stmt = (
            select(
                MlPredictionModel.model_version,
                MlPredictionModel.band,
                func.count().label("rows"),
                correct.label("correct"),
            )
            .select_from(ReplayLabelModel)
            .join(first, first.c.txn_id == ReplayLabelModel.transaction_id)
            .join(
                MlPredictionModel,
                and_(
                    MlPredictionModel.txn_id == first.c.txn_id,
                    MlPredictionModel.created_at == first.c.first_at,
                    MlPredictionModel.user_id == user_id,
                ),
            )
            .where(ReplayLabelModel.user_id == user_id)
            .group_by(MlPredictionModel.model_version, MlPredictionModel.band)
            .order_by(MlPredictionModel.model_version, MlPredictionModel.band)
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            ReplayAccuracyRow(model_version=r[0], band=r[1], rows=int(r[2]), correct=int(r[3] or 0))
            for r in rows
        ]

    async def get_stream(self, user_id: UUID) -> ReplayStream | None:
        m = await self._session.get(ReplayStreamModel, user_id)
        return _stream(m) if m is not None else None

    async def save_stream(self, stream: ReplayStream) -> ReplayStream:
        m = await self._session.get(ReplayStreamModel, stream.user_id)
        if m is None:
            m = ReplayStreamModel(user_id=stream.user_id)
            self._session.add(m)
        m.seed = stream.seed
        m.rows_per_minute = stream.rows_per_minute
        m.total_rows = stream.total_rows
        m.cursor = stream.cursor
        m.active = stream.active
        m.started_at = stream.started_at
        m.updated_at = datetime.now(UTC)
        await self._session.commit()
        await self._session.refresh(m)
        return _stream(m)

    async def advance_stream(
        self, *, user_id: UUID, expected_cursor: int, new_cursor: int, active: bool
    ) -> bool:
        """Compare-and-set on the cursor, so two concurrent ticks never ingest the same rows."""
        result = await self._session.execute(
            update(ReplayStreamModel)
            .where(
                ReplayStreamModel.user_id == user_id,
                ReplayStreamModel.cursor == expected_cursor,
            )
            .values(cursor=new_cursor, active=active, updated_at=datetime.now(UTC))
        )
        await self._session.commit()
        return bool(result.rowcount)  # type: ignore[attr-defined]
