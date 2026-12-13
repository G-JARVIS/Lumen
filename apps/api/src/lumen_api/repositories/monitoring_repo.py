"""Rows behind Model Health: scored transactions, hidden replay labels and stored drift.

Every query takes a :class:`MonitoringScope`: one account's rows, or (for operators) all of them.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import Subquery, and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.model_monitoring import (
    DailyAccuracy,
    DriftLevel,
    DriftPoint,
    DriftReport,
    MonitoringScope,
    PredictionSample,
)
from lumen_api.repositories.models import (
    MlDriftSnapshotModel,
    MlPredictionModel,
    ReplayLabelModel,
    TransactionModel,
    UserModel,
)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _first_predictions(scope: MonitoringScope) -> Subquery:
    """Each transaction's first prediction: the one made online, before any correction."""
    stmt = select(
        MlPredictionModel.txn_id.label("txn_id"),
        func.min(MlPredictionModel.created_at).label("first_at"),
    ).group_by(MlPredictionModel.txn_id)
    if scope.user_id is not None:
        stmt = stmt.where(MlPredictionModel.user_id == scope.user_id)
    return stmt.subquery()


class SqlAlchemyMonitoringRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_demo_account_ids(self) -> list[UUID]:
        stmt = select(UserModel.id).where(UserModel.is_demo.is_(True)).order_by(UserModel.id)
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_samples(
        self, scope: MonitoringScope, *, model_version: str, since: date, until: date
    ) -> list[PredictionSample]:
        first = _first_predictions(scope)
        # The model reads the merchant text, or the description without one (MlService).
        text = func.coalesce(
            func.nullif(TransactionModel.merchant_raw, ""), TransactionModel.description, ""
        )
        stmt = (
            select(
                TransactionModel.occurred_at,
                func.length(func.trim(text)),
                TransactionModel.amount_minor,
                MlPredictionModel.predicted_label,
                MlPredictionModel.confidence,
                MlPredictionModel.band,
                MlPredictionModel.explanation,
            )
            .join(first, first.c.txn_id == TransactionModel.id)
            .join(
                MlPredictionModel,
                and_(
                    MlPredictionModel.txn_id == first.c.txn_id,
                    MlPredictionModel.created_at == first.c.first_at,
                ),
            )
            .where(
                MlPredictionModel.model_version == model_version,
                TransactionModel.occurred_at >= datetime.combine(since, time.min, UTC),
                TransactionModel.occurred_at
                < datetime.combine(until + timedelta(days=1), time.min, UTC),
            )
        )
        if scope.user_id is not None:
            stmt = stmt.where(
                TransactionModel.user_id == scope.user_id,
                MlPredictionModel.user_id == scope.user_id,
            )
        return [
            PredictionSample(
                day=_utc(occurred_at).date(),
                text_length=int(length or 0),
                amount_minor=int(amount),
                category=label,
                confidence=float(confidence),
                band=band,
            )
            for occurred_at, length, amount, label, confidence, band, explanation in (
                await self._session.execute(stmt)
            ).all()
            # A user's own rule for a merchant decides without the model.
            if (explanation or {}).get("source") != "override"
        ]

    async def list_daily_accuracy(self, scope: MonitoringScope) -> list[DailyAccuracy]:
        first = _first_predictions(scope)
        stmt = (
            select(
                TransactionModel.occurred_at,
                MlPredictionModel.model_version,
                MlPredictionModel.band,
                MlPredictionModel.predicted_label == ReplayLabelModel.true_label,
            )
            .select_from(ReplayLabelModel)
            .join(TransactionModel, TransactionModel.id == ReplayLabelModel.transaction_id)
            .join(first, first.c.txn_id == ReplayLabelModel.transaction_id)
            .join(
                MlPredictionModel,
                and_(
                    MlPredictionModel.txn_id == first.c.txn_id,
                    MlPredictionModel.created_at == first.c.first_at,
                ),
            )
        )
        if scope.user_id is not None:
            stmt = stmt.where(
                ReplayLabelModel.user_id == scope.user_id,
                MlPredictionModel.user_id == scope.user_id,
            )
        totals: dict[tuple[date, str, str], list[int]] = {}
        for occurred_at, version, band, correct in (await self._session.execute(stmt)).all():
            bucket = totals.setdefault((_utc(occurred_at).date(), version, band), [0, 0])
            bucket[0] += 1
            bucket[1] += int(bool(correct))
        return [
            DailyAccuracy(day=day, model_version=version, band=band, rows=n, correct=ok)
            for (day, version, band), (n, ok) in sorted(totals.items())
        ]

    async def replace_drift(
        self,
        scope: MonitoringScope,
        *,
        model_version: str,
        since: date,
        points: Sequence[DriftPoint],
        computed_at: datetime,
    ) -> None:
        """Replace the scope's points for windows ending on or after ``since``, in one commit."""
        await self._session.execute(
            delete(MlDriftSnapshotModel).where(
                MlDriftSnapshotModel.scope == scope.key,
                MlDriftSnapshotModel.model_version == model_version,
                MlDriftSnapshotModel.window_end >= since,
            )
        )
        self._session.add_all(
            MlDriftSnapshotModel(
                scope=scope.key,
                user_id=scope.user_id,
                model_version=model_version,
                feature=p.feature,
                band=p.band,
                window_start=p.window_start,
                window_end=p.window_end,
                live_rows=p.live_rows,
                reference_rows=p.reference_rows,
                psi=p.psi,
                noise_limit=p.noise_limit,
                level=p.level.value,
                counts=list(p.counts),
                computed_at=computed_at,
            )
            for p in points
        )
        await self._session.commit()

    async def get_drift(self, scope: MonitoringScope, *, model_version: str) -> DriftReport:
        stmt = (
            select(MlDriftSnapshotModel)
            .where(
                MlDriftSnapshotModel.scope == scope.key,
                MlDriftSnapshotModel.model_version == model_version,
            )
            .order_by(
                MlDriftSnapshotModel.window_end,
                MlDriftSnapshotModel.feature,
                MlDriftSnapshotModel.band,
            )
        )
        if scope.user_id is not None:
            stmt = stmt.where(MlDriftSnapshotModel.user_id == scope.user_id)
        rows = (await self._session.execute(stmt)).scalars().all()
        return DriftReport(
            points=[
                DriftPoint(
                    model_version=m.model_version,
                    feature=m.feature,
                    band=m.band,
                    window_start=m.window_start,
                    window_end=m.window_end,
                    live_rows=m.live_rows,
                    reference_rows=m.reference_rows,
                    psi=m.psi,
                    noise_limit=m.noise_limit,
                    level=DriftLevel(m.level),
                    counts=tuple(m.counts),
                )
                for m in rows
            ],
            computed_at=max((_utc(m.computed_at) for m in rows), default=None),
        )
