from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import Table, bindparam, delete, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import (
    FeedbackUndoResult,
    FeedbackUndoStatus,
    MlFeedback,
    MlPrediction,
    MlReviewQueueItem,
    ModelVersion,
    ModelVersionStatus,
    PredictionWrite,
    UserMerchantOverride,
    UserSeenMerchant,
)
from lumen_api.repositories.models import (
    MlFeedbackModel,
    MlPredictionModel,
    ModelVersionModel,
    TransactionModel,
    UserMerchantOverrideModel,
    UserSeenMerchantModel,
)


def _to_model_version(m: ModelVersionModel) -> ModelVersion:
    return ModelVersion(
        id=m.id,
        name=m.name,
        version=m.version,
        metrics=dict(m.metrics),
        artifact_path=m.artifact_path,
        status=ModelVersionStatus(m.status),
        created_at=m.created_at,
    )


def _to_prediction(m: MlPredictionModel) -> MlPrediction:
    return MlPrediction(
        id=m.id,
        user_id=m.user_id,
        txn_id=m.txn_id,
        model_name=m.model_name,
        model_version=m.model_version,
        predicted_label=m.predicted_label,
        confidence=float(m.confidence),
        band=m.band,
        margin=float(m.margin) if m.margin is not None else None,
        is_ambiguous=m.is_ambiguous,
        unseen_score=float(m.unseen_score) if m.unseen_score is not None else None,
        explanation=dict(m.explanation),
        created_at=m.created_at,
    )


def _to_feedback(m: MlFeedbackModel) -> MlFeedback:
    return MlFeedback(
        id=m.id,
        user_id=m.user_id,
        txn_id=m.txn_id,
        prediction_id=m.prediction_id,
        merchant_norm=m.merchant_norm,
        description=m.description,
        predicted_label=m.predicted_label,
        user_label=m.user_label,
        band=m.band,
        created_at=m.created_at,
        category_id=m.category_id,
        undone_at=m.undone_at,
    )


def _to_override(m: UserMerchantOverrideModel) -> UserMerchantOverride:
    return UserMerchantOverride(
        id=m.id,
        user_id=m.user_id,
        merchant_norm=m.merchant_norm,
        category_id=m.category_id,
        category_name=m.category_name,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_seen_merchant(m: UserSeenMerchantModel) -> UserSeenMerchant:
    return UserSeenMerchant(
        id=m.id,
        user_id=m.user_id,
        merchant_norm=m.merchant_norm,
        first_seen_at=m.first_seen_at,
        last_seen_at=m.last_seen_at,
    )


class SqlAlchemyMlRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_active_model_version(self, name: str) -> ModelVersion | None:
        stmt = (
            select(ModelVersionModel)
            .where(
                ModelVersionModel.name == name,
                ModelVersionModel.status == ModelVersionStatus.ACTIVE.value,
            )
            .order_by(ModelVersionModel.created_at.desc())
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_model_version(row) if row is not None else None

    async def promote_model_version(
        self,
        *,
        name: str,
        version: str,
        metrics: dict[str, object],
        artifact_path: str | None,
    ) -> ModelVersion:
        await self._session.execute(
            update(ModelVersionModel)
            .where(
                ModelVersionModel.name == name,
                ModelVersionModel.status == ModelVersionStatus.ACTIVE.value,
            )
            .values(status=ModelVersionStatus.RETIRED.value)
        )
        existing_stmt = select(ModelVersionModel).where(
            ModelVersionModel.name == name,
            ModelVersionModel.version == version,
        )
        existing = (await self._session.execute(existing_stmt)).scalar_one_or_none()
        if existing is not None:
            existing.metrics = dict(metrics)
            existing.artifact_path = artifact_path
            existing.status = ModelVersionStatus.ACTIVE.value
            await self._session.commit()
            await self._session.refresh(existing)
            return _to_model_version(existing)

        model = ModelVersionModel(
            name=name,
            version=version,
            metrics=dict(metrics),
            artifact_path=artifact_path,
            status=ModelVersionStatus.ACTIVE.value,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_model_version(model)

    async def create_prediction(
        self,
        *,
        user_id: UUID,
        txn_id: UUID,
        model_name: str,
        model_version: str,
        predicted_label: str,
        confidence: float,
        band: str,
        margin: float | None,
        is_ambiguous: bool,
        unseen_score: float | None,
        explanation: dict[str, object],
    ) -> MlPrediction:
        clamped_conf = max(0.0, min(1.0, float(confidence)))
        model = MlPredictionModel(
            user_id=user_id,
            txn_id=txn_id,
            model_name=model_name,
            model_version=model_version,
            predicted_label=predicted_label,
            confidence=Decimal(f"{clamped_conf:.4f}"),
            band=band,
            margin=Decimal(f"{max(0.0, min(1.0, margin)):.4f}") if margin is not None else None,
            is_ambiguous=is_ambiguous,
            unseen_score=(
                Decimal(f"{max(0.0, min(1.0, unseen_score)):.4f}")
                if unseen_score is not None
                else None
            ),
            explanation=dict(explanation),
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_prediction(model)

    async def save_predictions_bulk(
        self, *, user_id: UUID, writes: Sequence[PredictionWrite]
    ) -> list[MlPrediction]:
        """Insert many predictions and apply their classifications in ONE commit.

        Only transactions owned by ``user_id`` are classified (the UPDATE is user-scoped).
        """
        if not writes:
            return []
        models = [
            MlPredictionModel(
                user_id=user_id,
                txn_id=w.txn_id,
                model_name=w.model_name,
                model_version=w.model_version,
                predicted_label=w.predicted_label,
                confidence=Decimal(f"{max(0.0, min(1.0, float(w.confidence))):.4f}"),
                band=w.band,
                margin=(
                    Decimal(f"{max(0.0, min(1.0, w.margin)):.4f}") if w.margin is not None else None
                ),
                is_ambiguous=w.is_ambiguous,
                unseen_score=(
                    Decimal(f"{max(0.0, min(1.0, w.unseen_score)):.4f}")
                    if w.unseen_score is not None
                    else None
                ),
                explanation=dict(w.explanation),
            )
            for w in writes
        ]
        self._session.add_all(models)
        await self._session.flush()

        classify = [w for w in writes if w.apply_classification]
        if classify:
            table = cast(Table, TransactionModel.__table__)
            stmt = (
                update(table)
                .where(table.c.id == bindparam("b_id"), table.c.user_id == user_id)
                .values(
                    category_id=bindparam("b_category_id"),
                    needs_review=bindparam("b_needs_review"),
                    merchant_norm=func.coalesce(
                        bindparam("b_merchant_norm"), table.c.merchant_norm
                    ),
                    updated_at=datetime.now(UTC),
                )
            )
            await self._session.execute(
                stmt,
                [
                    {
                        "b_id": w.txn_id,
                        "b_category_id": w.category_id,
                        "b_needs_review": w.needs_review,
                        "b_merchant_norm": w.merchant_norm,
                    }
                    for w in classify
                ],
            )
        out = [_to_prediction(m) for m in models]
        await self._session.commit()
        return out

    async def list_predicted_txn_ids(self, user_id: UUID, txn_ids: Sequence[UUID]) -> set[UUID]:
        """Which of these transactions already have at least one prediction (user-scoped)."""
        if not txn_ids:
            return set()
        stmt = (
            select(MlPredictionModel.txn_id)
            .where(
                MlPredictionModel.user_id == user_id,
                MlPredictionModel.txn_id.in_(list(txn_ids)),
            )
            .distinct()
        )
        return {UUID(str(r)) for r in (await self._session.execute(stmt)).scalars().all()}

    async def get_overrides_for_user(
        self, user_id: UUID, merchant_norms: Sequence[str]
    ) -> dict[str, UserMerchantOverride]:
        """The user's category overrides for these merchants, keyed by merchant_norm."""
        norms = sorted(set(merchant_norms))
        if not norms:
            return {}
        out: dict[str, UserMerchantOverride] = {}
        for start in range(0, len(norms), 1000):
            stmt = select(UserMerchantOverrideModel).where(
                UserMerchantOverrideModel.user_id == user_id,
                UserMerchantOverrideModel.merchant_norm.in_(norms[start : start + 1000]),
            )
            for row in (await self._session.execute(stmt)).scalars().all():
                out[row.merchant_norm] = _to_override(row)
        return out

    async def get_prediction_for_user(
        self, user_id: UUID, prediction_id: UUID
    ) -> MlPrediction | None:
        stmt = select(MlPredictionModel).where(
            MlPredictionModel.id == prediction_id,
            MlPredictionModel.user_id == user_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_prediction(row) if row is not None else None

    async def get_latest_prediction_for_txn(
        self, user_id: UUID, txn_id: UUID
    ) -> MlPrediction | None:
        stmt = (
            select(MlPredictionModel)
            .where(
                MlPredictionModel.user_id == user_id,
                MlPredictionModel.txn_id == txn_id,
            )
            .order_by(MlPredictionModel.created_at.desc())
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_prediction(row) if row is not None else None

    async def get_latest_predictions_for_txns(
        self, user_id: UUID, txn_ids: Sequence[UUID]
    ) -> dict[UUID, MlPrediction]:
        """Latest prediction per transaction for one page, in a single user-scoped query."""
        if not txn_ids:
            return {}
        stmt = (
            select(MlPredictionModel)
            .where(
                MlPredictionModel.user_id == user_id,
                MlPredictionModel.txn_id.in_(list(txn_ids)),
            )
            .order_by(MlPredictionModel.created_at.asc(), MlPredictionModel.id.asc())
        )
        latest: dict[UUID, MlPrediction] = {}
        for row in (await self._session.execute(stmt)).scalars().all():
            latest[row.txn_id] = _to_prediction(row)  # ascending order: last write wins
        return latest

    async def create_feedback(
        self,
        *,
        user_id: UUID,
        txn_id: UUID,
        prediction_id: UUID,
        merchant_norm: str | None,
        description: str | None,
        predicted_label: str,
        user_label: str,
        band: str,
    ) -> MlFeedback:
        model = MlFeedbackModel(
            user_id=user_id,
            txn_id=txn_id,
            prediction_id=prediction_id,
            merchant_norm=merchant_norm,
            description=description,
            predicted_label=predicted_label,
            user_label=user_label,
            band=band,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_feedback(model)

    async def _latest_active_feedback(self, user_id: UUID, txn_id: UUID) -> MlFeedbackModel | None:
        stmt = (
            select(MlFeedbackModel)
            .where(
                MlFeedbackModel.user_id == user_id,
                MlFeedbackModel.txn_id == txn_id,
                MlFeedbackModel.undone_at.is_(None),
            )
            .order_by(MlFeedbackModel.created_at.desc(), MlFeedbackModel.id.desc())
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def _locked_txn(self, user_id: UUID, txn_id: UUID) -> TransactionModel | None:
        """The user's transaction, row-locked so feedback on it is serialised (Postgres)."""
        stmt = (
            select(TransactionModel)
            .where(TransactionModel.id == txn_id, TransactionModel.user_id == user_id)
            .with_for_update()
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def record_feedback(
        self,
        *,
        user_id: UUID,
        txn_id: UUID,
        prediction_id: UUID,
        category_id: UUID,
        category_name: str,
        merchant_norm: str | None,
        description: str | None,
        predicted_label: str,
        band: str,
    ) -> tuple[MlFeedback, bool] | None:
        """Apply a category answer in one database transaction; (feedback, created).

        Repeating the latest active answer for a transaction returns that row (created=False)
        and changes nothing. Otherwise the transaction, merchant override and seen-merchant
        state are updated, and the row keeps a snapshot of what they were for undo.
        Returns None when the transaction does not belong to the user.
        """
        txn = await self._locked_txn(user_id, txn_id)
        if txn is None:
            await self._session.rollback()
            return None
        latest = await self._latest_active_feedback(user_id, txn_id)
        if (
            latest is not None
            and latest.category_id == category_id
            and txn.category_id == category_id
            and not txn.needs_review
        ):
            await self._session.commit()
            return _to_feedback(latest), False

        override: UserMerchantOverrideModel | None = None
        seen: UserSeenMerchantModel | None = None
        if merchant_norm is not None:
            override = (
                await self._session.execute(
                    select(UserMerchantOverrideModel).where(
                        UserMerchantOverrideModel.user_id == user_id,
                        UserMerchantOverrideModel.merchant_norm == merchant_norm,
                    )
                )
            ).scalar_one_or_none()
            seen = (
                await self._session.execute(
                    select(UserSeenMerchantModel).where(
                        UserSeenMerchantModel.user_id == user_id,
                        UserSeenMerchantModel.merchant_norm == merchant_norm,
                    )
                )
            ).scalar_one_or_none()

        now = datetime.now(UTC)
        feedback = MlFeedbackModel(
            user_id=user_id,
            txn_id=txn_id,
            prediction_id=prediction_id,
            merchant_norm=merchant_norm,
            description=description,
            predicted_label=predicted_label,
            user_label=category_name,
            band=band,
            created_at=now,
            category_id=category_id,
            prev_category_id=txn.category_id,
            prev_needs_review=txn.needs_review,
            prev_merchant_norm=txn.merchant_norm,
            prev_override_category_id=override.category_id if override else None,
            prev_override_category_name=override.category_name if override else None,
            merchant_was_seen=seen is not None if merchant_norm is not None else None,
        )
        self._session.add(feedback)

        txn.category_id = category_id
        txn.needs_review = False
        if merchant_norm is not None:
            txn.merchant_norm = merchant_norm
        txn.updated_at = now

        if merchant_norm is not None:
            if override is not None:
                override.category_id = category_id
                override.category_name = category_name
                override.updated_at = now
            else:
                self._session.add(
                    UserMerchantOverrideModel(
                        user_id=user_id,
                        merchant_norm=merchant_norm,
                        category_id=category_id,
                        category_name=category_name,
                        created_at=now,
                        updated_at=now,
                    )
                )
            if seen is not None:
                seen.last_seen_at = now
            else:
                self._session.add(
                    UserSeenMerchantModel(
                        user_id=user_id,
                        merchant_norm=merchant_norm,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                )

        await self._session.commit()
        await self._session.refresh(feedback)
        return _to_feedback(feedback), True

    async def undo_feedback(self, *, user_id: UUID, feedback_id: UUID) -> FeedbackUndoResult:
        """Put back what one feedback row changed, in one database transaction.

        Only the latest active answer on a transaction can be undone. The merchant override and
        seen-merchant state are restored only while no later answer for the same merchant exists
        and the override still holds this answer's category.
        """
        fb = (
            await self._session.execute(
                select(MlFeedbackModel).where(
                    MlFeedbackModel.id == feedback_id, MlFeedbackModel.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        if fb is None:
            await self._session.rollback()
            return FeedbackUndoResult(FeedbackUndoStatus.NOT_FOUND)
        txn = await self._locked_txn(user_id, fb.txn_id)
        if txn is None:
            await self._session.rollback()
            return FeedbackUndoResult(FeedbackUndoStatus.NOT_FOUND)

        def result(status: FeedbackUndoStatus) -> FeedbackUndoResult:
            return FeedbackUndoResult(
                status,
                feedback=_to_feedback(fb),
                category_id=txn.category_id,
                needs_review=txn.needs_review,
            )

        if fb.undone_at is not None:
            await self._session.commit()
            return result(FeedbackUndoStatus.ALREADY_UNDONE)
        if fb.prev_needs_review is None:
            await self._session.commit()
            return result(FeedbackUndoStatus.NOT_UNDOABLE)
        latest = await self._latest_active_feedback(user_id, fb.txn_id)
        if latest is None or latest.id != fb.id:
            await self._session.commit()
            return result(FeedbackUndoStatus.SUPERSEDED)

        now = datetime.now(UTC)
        txn.category_id = fb.prev_category_id
        txn.needs_review = fb.prev_needs_review
        txn.merchant_norm = fb.prev_merchant_norm
        txn.updated_at = now

        if fb.merchant_norm is not None:
            later_for_merchant = (
                await self._session.execute(
                    select(
                        exists().where(
                            MlFeedbackModel.user_id == user_id,
                            MlFeedbackModel.merchant_norm == fb.merchant_norm,
                            MlFeedbackModel.undone_at.is_(None),
                            MlFeedbackModel.id != fb.id,
                            MlFeedbackModel.created_at >= fb.created_at,
                        )
                    )
                )
            ).scalar_one()
            if not later_for_merchant:
                override = (
                    await self._session.execute(
                        select(UserMerchantOverrideModel).where(
                            UserMerchantOverrideModel.user_id == user_id,
                            UserMerchantOverrideModel.merchant_norm == fb.merchant_norm,
                        )
                    )
                ).scalar_one_or_none()
                if override is not None and override.category_id == fb.category_id:
                    if (
                        fb.prev_override_category_id is not None
                        and fb.prev_override_category_name is not None
                    ):
                        override.category_id = fb.prev_override_category_id
                        override.category_name = fb.prev_override_category_name
                        override.updated_at = now
                    else:
                        await self._session.delete(override)
                if fb.merchant_was_seen is False:
                    await self._session.execute(
                        delete(UserSeenMerchantModel).where(
                            UserSeenMerchantModel.user_id == user_id,
                            UserSeenMerchantModel.merchant_norm == fb.merchant_norm,
                        )
                    )

        fb.undone_at = now
        await self._session.commit()
        await self._session.refresh(fb)
        await self._session.refresh(txn)
        return result(FeedbackUndoStatus.UNDONE)

    async def list_all_feedback(self) -> list[MlFeedback]:
        """Every active (not undone) answer, oldest first: the retraining set."""
        stmt = (
            select(MlFeedbackModel)
            .where(MlFeedbackModel.undone_at.is_(None))
            .order_by(MlFeedbackModel.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_feedback(r) for r in rows]

    async def list_feedback_for_user(self, user_id: UUID) -> list[MlFeedback]:
        """This user's active (not undone) answers, oldest first."""
        stmt = (
            select(MlFeedbackModel)
            .where(MlFeedbackModel.user_id == user_id, MlFeedbackModel.undone_at.is_(None))
            .order_by(MlFeedbackModel.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_feedback(r) for r in rows]

    async def first_prediction_band_counts(self, user_id: UUID) -> dict[str, int]:
        """Band of each transaction's first (online) prediction, counted, for one user."""
        first = (
            select(
                MlPredictionModel.txn_id.label("txn_id"),
                func.min(MlPredictionModel.created_at).label("first_at"),
            )
            .where(MlPredictionModel.user_id == user_id)
            .group_by(MlPredictionModel.txn_id)
            .subquery()
        )
        stmt = (
            select(MlPredictionModel.band, func.count())
            .join(
                first,
                (MlPredictionModel.txn_id == first.c.txn_id)
                & (MlPredictionModel.created_at == first.c.first_at),
            )
            .where(MlPredictionModel.user_id == user_id)
            .group_by(MlPredictionModel.band)
        )
        rows = (await self._session.execute(stmt)).all()
        return {str(band): int(n) for band, n in rows}

    async def get_override_for_user(
        self, user_id: UUID, merchant_norm: str
    ) -> UserMerchantOverride | None:
        stmt = select(UserMerchantOverrideModel).where(
            UserMerchantOverrideModel.user_id == user_id,
            UserMerchantOverrideModel.merchant_norm == merchant_norm,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_override(row) if row is not None else None

    async def upsert_override_for_user(
        self,
        *,
        user_id: UUID,
        merchant_norm: str,
        category_id: UUID,
        category_name: str,
    ) -> UserMerchantOverride:
        stmt = select(UserMerchantOverrideModel).where(
            UserMerchantOverrideModel.user_id == user_id,
            UserMerchantOverrideModel.merchant_norm == merchant_norm,
        )
        existing = (await self._session.execute(stmt)).scalar_one_or_none()
        now = datetime.now(UTC)
        if existing is not None:
            existing.category_id = category_id
            existing.category_name = category_name
            existing.updated_at = now
            await self._session.commit()
            await self._session.refresh(existing)
            return _to_override(existing)

        model = UserMerchantOverrideModel(
            user_id=user_id,
            merchant_norm=merchant_norm,
            category_id=category_id,
            category_name=category_name,
            created_at=now,
            updated_at=now,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_override(model)

    async def list_seen_merchants_for_user(self, user_id: UUID) -> set[str]:
        stmt = select(UserSeenMerchantModel.merchant_norm).where(
            UserSeenMerchantModel.user_id == user_id
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return {str(r) for r in rows}

    async def mark_merchant_seen_for_user(
        self, user_id: UUID, merchant_norm: str
    ) -> UserSeenMerchant:
        stmt = select(UserSeenMerchantModel).where(
            UserSeenMerchantModel.user_id == user_id,
            UserSeenMerchantModel.merchant_norm == merchant_norm,
        )
        existing = (await self._session.execute(stmt)).scalar_one_or_none()
        now = datetime.now(UTC)
        if existing is not None:
            existing.last_seen_at = now
            await self._session.commit()
            await self._session.refresh(existing)
            return _to_seen_merchant(existing)

        model = UserSeenMerchantModel(
            user_id=user_id,
            merchant_norm=merchant_norm,
            first_seen_at=now,
            last_seen_at=now,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_seen_merchant(model)

    async def set_transaction_classification(
        self,
        *,
        user_id: UUID,
        txn_id: UUID,
        category_id: UUID | None,
        needs_review: bool,
        merchant_norm: str | None = None,
    ) -> None:
        values: dict[str, object] = {
            "needs_review": needs_review,
            "updated_at": datetime.now(UTC),
        }
        if category_id is not None:
            values["category_id"] = category_id
        if merchant_norm is not None:
            values["merchant_norm"] = merchant_norm
        stmt = (
            update(TransactionModel)
            .where(
                TransactionModel.id == txn_id,
                TransactionModel.user_id == user_id,
            )
            .values(**values)
        )
        await self._session.execute(stmt)
        await self._session.commit()

    async def list_review_queue_for_user(
        self, user_id: UUID, *, limit: int = 20, offset: int = 0
    ) -> tuple[list[MlReviewQueueItem], int]:
        latest_pred_subq = (
            select(
                MlPredictionModel.txn_id,
                func.max(MlPredictionModel.created_at).label("max_created_at"),
            )
            .where(MlPredictionModel.user_id == user_id)
            .group_by(MlPredictionModel.txn_id)
            .subquery()
        )

        base_join = (
            select(TransactionModel, MlPredictionModel)
            .join(
                latest_pred_subq,
                TransactionModel.id == latest_pred_subq.c.txn_id,
            )
            .join(
                MlPredictionModel,
                (MlPredictionModel.txn_id == latest_pred_subq.c.txn_id)
                & (MlPredictionModel.created_at == latest_pred_subq.c.max_created_at)
                & (MlPredictionModel.user_id == user_id),
            )
            .where(
                TransactionModel.user_id == user_id,
                TransactionModel.needs_review.is_(True),
            )
        )

        count_stmt = select(func.count()).select_from(base_join.subquery())
        total = int((await self._session.execute(count_stmt)).scalar_one())

        ranked_stmt = (
            base_join.order_by(
                MlPredictionModel.confidence.asc(),
                MlPredictionModel.margin.asc(),
                TransactionModel.occurred_at.desc(),
            )
            .offset(offset)
            .limit(limit)
        )
        rows = (await self._session.execute(ranked_stmt)).all()
        items: list[MlReviewQueueItem] = []
        for txn, pred in rows:
            conf = float(pred.confidence)
            features_raw = pred.explanation.get("top_features", [])
            features = [str(f) for f in features_raw] if isinstance(features_raw, list) else []
            items.append(
                MlReviewQueueItem(
                    transaction_id=txn.id,
                    prediction_id=pred.id,
                    merchant_raw=txn.merchant_raw,
                    merchant_norm=txn.merchant_norm,
                    description=txn.description,
                    amount_minor=txn.amount_minor,
                    occurred_at=txn.occurred_at,
                    predicted_label=pred.predicted_label,
                    confidence=conf,
                    margin=float(pred.margin) if pred.margin is not None else None,
                    band=pred.band,
                    is_ambiguous=pred.is_ambiguous,
                    unseen_score=(
                        float(pred.unseen_score) if pred.unseen_score is not None else None
                    ),
                    uncertainty=round(1.0 - conf, 4),
                    explanation=features,
                    model_version=pred.model_version,
                )
            )
        return items, total
