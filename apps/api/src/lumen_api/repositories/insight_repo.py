from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import (
    Insight,
    InsightFeedback,
    InsightFeedbackRecord,
    RecurringCandidateEntity,
)
from lumen_api.repositories.models import (
    InsightFeedbackModel,
    InsightModel,
    RecurringCandidateModel,
    TransactionModel,
    UserAnomalyPreferenceModel,
)


def _to_insight(m: InsightModel) -> Insight:
    return Insight(
        id=m.id,
        user_id=m.user_id,
        txn_id=m.txn_id,
        type=m.type,
        severity=m.severity,
        payload=dict(m.payload),
        status=m.status,
        created_at=m.created_at,
    )


def _to_feedback(m: InsightFeedbackModel) -> InsightFeedback:
    return InsightFeedback(
        id=m.id,
        user_id=m.user_id,
        insight_id=m.insight_id,
        feedback=m.feedback,
        anomaly_type=m.anomaly_type,
        created_at=m.created_at,
    )


def _to_recurring(m: RecurringCandidateModel) -> RecurringCandidateEntity:
    return RecurringCandidateEntity(
        id=m.id,
        user_id=m.user_id,
        merchant_norm=m.merchant_norm,
        interval=m.interval,
        amount_minor=int(m.amount_minor),
        annualised_cost_minor=int(m.annualised_cost_minor),
        expected_next_date=m.expected_next_date,
        confidence=float(m.confidence),
        is_variable=m.is_variable,
        occurrence_count=m.occurrence_count,
        reason=m.reason,
        config_version=m.config_version,
        status=m.status,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


class SqlAlchemyInsightRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_for_user(self, user_id: UUID, insight_id: UUID) -> Insight | None:
        stmt = select(InsightModel).where(
            InsightModel.id == insight_id,
            InsightModel.user_id == user_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_insight(row) if row is not None else None

    async def exists_for_txn_type(self, user_id: UUID, txn_id: UUID, insight_type: str) -> bool:
        stmt = select(func.count(InsightModel.id)).where(
            InsightModel.user_id == user_id,
            InsightModel.txn_id == txn_id,
            InsightModel.type == insight_type,
        )
        cnt = int((await self._session.execute(stmt)).scalar_one())
        return cnt > 0

    async def count_for_user_txn_window(
        self, user_id: UUID, start_utc: datetime, end_utc: datetime
    ) -> int:
        stmt = (
            select(func.count(InsightModel.id))
            .join(TransactionModel, TransactionModel.id == InsightModel.txn_id)
            .where(
                InsightModel.user_id == user_id,
                TransactionModel.user_id == user_id,
                TransactionModel.occurred_at >= start_utc,
                TransactionModel.occurred_at < end_utc,
            )
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        txn_id: UUID | None,
        insight_type: str,
        severity: str,
        payload: dict[str, object],
        created_at: datetime | None = None,
    ) -> Insight:
        model = InsightModel(
            user_id=user_id,
            txn_id=txn_id,
            type=insight_type,
            severity=severity,
            payload=dict(payload),
            status="open",
            created_at=created_at or datetime.now(UTC),
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_insight(model)

    async def list_for_user(
        self,
        user_id: UUID,
        *,
        insight_type: str | None = None,
        status: str | None = None,
        severity: str | None = None,
        limit: int = 50,
    ) -> list[Insight]:
        stmt = select(InsightModel).where(InsightModel.user_id == user_id)
        if insight_type is not None:
            stmt = stmt.where(InsightModel.type == insight_type)
        if status is not None:
            stmt = stmt.where(InsightModel.status == status)
        if severity is not None:
            stmt = stmt.where(InsightModel.severity == severity)
        stmt = stmt.order_by(InsightModel.created_at.desc()).limit(limit)
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_insight(r) for r in rows]

    async def update_status_for_user(
        self, user_id: UUID, insight_id: UUID, status: str
    ) -> Insight | None:
        stmt = select(InsightModel).where(
            InsightModel.id == insight_id,
            InsightModel.user_id == user_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        row.status = status
        await self._session.commit()
        await self._session.refresh(row)
        return _to_insight(row)

    async def create_feedback(
        self,
        *,
        user_id: UUID,
        insight_id: UUID,
        feedback: str,
        anomaly_type: str,
    ) -> InsightFeedback:
        model = InsightFeedbackModel(
            user_id=user_id,
            insight_id=insight_id,
            feedback=feedback,
            anomaly_type=anomaly_type,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_feedback(model)

    async def get_anomaly_weight(self, user_id: UUID, anomaly_type: str) -> float:
        stmt = select(UserAnomalyPreferenceModel).where(
            UserAnomalyPreferenceModel.user_id == user_id,
            UserAnomalyPreferenceModel.anomaly_type == anomaly_type,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return float(row.weight_multiplier) if row is not None else 1.0

    async def record_feedback(
        self,
        *,
        user_id: UUID,
        insight_id: UUID,
        feedback: str,
        status: str,
        anomaly_type: str,
        downweight_factor: float | None,
    ) -> InsightFeedbackRecord | None:
        # Lock the insight so two concurrent answers serialise: the second sees the first.
        row = (
            await self._session.execute(
                select(InsightModel)
                .where(InsightModel.id == insight_id, InsightModel.user_id == user_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        latest = (
            await self._session.execute(
                select(InsightFeedbackModel)
                .where(
                    InsightFeedbackModel.user_id == user_id,
                    InsightFeedbackModel.insight_id == insight_id,
                )
                .order_by(InsightFeedbackModel.created_at.desc(), InsightFeedbackModel.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest is not None and latest.feedback == feedback and row.status == status:
            weight = await self.get_anomaly_weight(user_id, anomaly_type)
            await self._session.commit()  # release the lock
            return InsightFeedbackRecord(
                insight=_to_insight(row),
                feedback=_to_feedback(latest),
                weight_multiplier=weight,
                created=False,
            )

        row.status = status
        model = InsightFeedbackModel(
            user_id=user_id,
            insight_id=insight_id,
            feedback=feedback,
            anomaly_type=anomaly_type,
        )
        self._session.add(model)
        if downweight_factor is not None:
            weight = await self._apply_downweight(user_id, anomaly_type, downweight_factor)
        else:
            weight = await self.get_anomaly_weight(user_id, anomaly_type)
        await self._session.commit()
        await self._session.refresh(row)
        await self._session.refresh(model)
        return InsightFeedbackRecord(
            insight=_to_insight(row),
            feedback=_to_feedback(model),
            weight_multiplier=weight,
            created=True,
        )

    async def downweight_anomaly_type(
        self, user_id: UUID, anomaly_type: str, factor: float = 0.80
    ) -> float:
        weight = await self._apply_downweight(user_id, anomaly_type, factor)
        await self._session.commit()
        return weight

    async def _apply_downweight(self, user_id: UUID, anomaly_type: str, factor: float) -> float:
        """Lower the user's weight for an anomaly type in the current transaction (no commit)."""
        stmt = select(UserAnomalyPreferenceModel).where(
            UserAnomalyPreferenceModel.user_id == user_id,
            UserAnomalyPreferenceModel.anomaly_type == anomaly_type,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        now = datetime.now(UTC)
        if row is None:
            new_weight = max(0.20, min(1.0, factor))
            row = UserAnomalyPreferenceModel(
                user_id=user_id,
                anomaly_type=anomaly_type,
                dismiss_count=1,
                weight_multiplier=Decimal(f"{new_weight:.3f}"),
                updated_at=now,
            )
            self._session.add(row)
        else:
            new_weight = max(0.20, float(row.weight_multiplier) * factor)
            row.dismiss_count += 1
            row.weight_multiplier = Decimal(f"{new_weight:.3f}")
            row.updated_at = now
        await self._session.flush()
        return float(row.weight_multiplier)


class SqlAlchemyRecurringRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_user(
        self, user_id: UUID, *, status: str | None = None
    ) -> list[RecurringCandidateEntity]:
        stmt = select(RecurringCandidateModel).where(RecurringCandidateModel.user_id == user_id)
        if status is not None:
            stmt = stmt.where(RecurringCandidateModel.status == status)
        stmt = stmt.order_by(RecurringCandidateModel.confidence.desc())
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_recurring(r) for r in rows]

    async def get_for_user(
        self, user_id: UUID, candidate_id: UUID
    ) -> RecurringCandidateEntity | None:
        stmt = select(RecurringCandidateModel).where(
            RecurringCandidateModel.id == candidate_id,
            RecurringCandidateModel.user_id == user_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_recurring(row) if row is not None else None

    async def get_by_merchant_for_user(
        self, user_id: UUID, merchant_norm: str
    ) -> RecurringCandidateEntity | None:
        stmt = select(RecurringCandidateModel).where(
            RecurringCandidateModel.user_id == user_id,
            RecurringCandidateModel.merchant_norm == merchant_norm,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_recurring(row) if row is not None else None

    async def upsert_detected_for_user(
        self,
        *,
        user_id: UUID,
        merchant_norm: str,
        interval: str,
        amount_minor: int,
        annualised_cost_minor: int,
        expected_next_date: date,
        confidence: float,
        is_variable: bool,
        occurrence_count: int,
        reason: str,
        config_version: str,
    ) -> RecurringCandidateEntity | None:
        stmt = select(RecurringCandidateModel).where(
            RecurringCandidateModel.user_id == user_id,
            RecurringCandidateModel.merchant_norm == merchant_norm,
        )
        now = datetime.now(UTC)
        confidence_dec = Decimal(f"{max(0.0, min(1.0, confidence)):.4f}")

        async def _update(existing: RecurringCandidateModel) -> RecurringCandidateEntity | None:
            # Never re-suggest a rejected merchant or overwrite a confirmed one's status
            if existing.status == "rejected":
                return None
            existing.interval = interval
            existing.amount_minor = amount_minor
            existing.annualised_cost_minor = annualised_cost_minor
            existing.expected_next_date = expected_next_date
            existing.confidence = confidence_dec
            existing.is_variable = is_variable
            existing.occurrence_count = occurrence_count
            existing.reason = reason
            existing.config_version = config_version
            existing.updated_at = now
            await self._session.commit()
            await self._session.refresh(existing)
            return _to_recurring(existing)

        existing = (await self._session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            return await _update(existing)

        model = RecurringCandidateModel(
            user_id=user_id,
            merchant_norm=merchant_norm,
            interval=interval,
            amount_minor=amount_minor,
            annualised_cost_minor=annualised_cost_minor,
            expected_next_date=expected_next_date,
            confidence=confidence_dec,
            is_variable=is_variable,
            occurrence_count=occurrence_count,
            reason=reason,
            config_version=config_version,
            status="detected",
            created_at=now,
            updated_at=now,
        )
        self._session.add(model)
        try:
            await self._session.commit()
        except IntegrityError:
            # A concurrent analysis task inserted the same (user_id, merchant_norm) between
            # our SELECT and INSERT (uq_recurring_candidates_user_merchant). Every earlier
            # write in this session was already committed, so the rollback only drops this
            # INSERT; update the winner's row instead of failing the whole analysis.
            await self._session.rollback()
            winner = (await self._session.execute(stmt)).scalar_one_or_none()
            if winner is None:
                raise
            return await _update(winner)
        await self._session.refresh(model)
        return _to_recurring(model)

    async def update_status_for_user(
        self, user_id: UUID, candidate_id: UUID, status: str
    ) -> RecurringCandidateEntity | None:
        stmt = select(RecurringCandidateModel).where(
            RecurringCandidateModel.id == candidate_id,
            RecurringCandidateModel.user_id == user_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        row.status = status
        row.updated_at = datetime.now(UTC)
        await self._session.commit()
        await self._session.refresh(row)
        return _to_recurring(row)
