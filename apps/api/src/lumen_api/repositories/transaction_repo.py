from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import and_, delete, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import (
    IngestedTransactionInput,
    Transaction,
    TransactionFilter,
    TransactionSource,
    TransactionSplit,
    TransactionSplitInput,
    TransactionType,
    TransferDirection,
)
from lumen_api.repositories.models import (
    TransactionModel,
    TransactionSplitModel,
    TransactionTagModel,
    WalletModel,
)


def _to_split(model: TransactionSplitModel) -> TransactionSplit:
    return TransactionSplit(
        id=model.id,
        user_id=model.user_id,
        transaction_id=model.transaction_id,
        category_id=model.category_id,
        amount_minor=model.amount_minor,
        note=model.note,
        created_at=model.created_at,
    )


def _to_transaction(
    model: TransactionModel,
    *,
    tags: list[str] | None = None,
    splits: list[TransactionSplit] | None = None,
) -> Transaction:
    return Transaction(
        id=model.id,
        user_id=model.user_id,
        wallet_id=model.wallet_id,
        amount_minor=model.amount_minor,
        type=TransactionType(model.type),
        direction=(TransferDirection(model.direction) if model.direction is not None else None),
        category_id=model.category_id,
        merchant_raw=model.merchant_raw,
        merchant_norm=model.merchant_norm,
        description=model.description,
        occurred_at=model.occurred_at,
        transfer_group_id=model.transfer_group_id,
        source=TransactionSource(model.source),
        import_batch_id=model.import_batch_id,
        row_hash=model.row_hash,
        needs_review=model.needs_review,
        created_at=model.created_at,
        updated_at=model.updated_at,
        tags=tags if tags is not None else [],
        splits=splits if splits is not None else [],
    )


class SqlAlchemyTransactionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _load_relations(
        self, txn_ids: list[UUID]
    ) -> tuple[dict[UUID, list[str]], dict[UUID, list[TransactionSplit]]]:
        if not txn_ids:
            return {}, {}

        tags_stmt = (
            select(TransactionTagModel)
            .where(TransactionTagModel.transaction_id.in_(txn_ids))
            .order_by(TransactionTagModel.tag.asc())
        )
        tags_res = await self._session.execute(tags_stmt)
        tags_map: dict[UUID, list[str]] = defaultdict(list)
        for t in tags_res.scalars().all():
            tags_map[t.transaction_id].append(t.tag)

        splits_stmt = (
            select(TransactionSplitModel)
            .where(TransactionSplitModel.transaction_id.in_(txn_ids))
            .order_by(TransactionSplitModel.created_at.asc())
        )
        splits_res = await self._session.execute(splits_stmt)
        splits_map: dict[UUID, list[TransactionSplit]] = defaultdict(list)
        for s in splits_res.scalars().all():
            splits_map[s.transaction_id].append(_to_split(s))

        return tags_map, splits_map

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        filters: TransactionFilter,
        cursor_occurred_at: datetime | None = None,
        cursor_id: UUID | None = None,
        limit: int = 20,
    ) -> tuple[list[Transaction], bool]:
        stmt = select(TransactionModel).where(TransactionModel.user_id == user_id)

        if filters.start_date is not None:
            stmt = stmt.where(TransactionModel.occurred_at >= filters.start_date)
        if filters.end_date is not None:
            stmt = stmt.where(TransactionModel.occurred_at <= filters.end_date)
        if filters.wallet_id is not None:
            stmt = stmt.where(TransactionModel.wallet_id == filters.wallet_id)
        if filters.category_id is not None:
            split_exists = exists(
                select(TransactionSplitModel.id).where(
                    TransactionSplitModel.transaction_id == TransactionModel.id,
                    TransactionSplitModel.category_id == filters.category_id,
                )
            )
            stmt = stmt.where(
                or_(TransactionModel.category_id == filters.category_id, split_exists)
            )
        if filters.type is not None:
            stmt = stmt.where(TransactionModel.type == filters.type.value)
        if filters.min_amount_minor is not None:
            stmt = stmt.where(TransactionModel.amount_minor >= filters.min_amount_minor)
        if filters.max_amount_minor is not None:
            stmt = stmt.where(TransactionModel.amount_minor <= filters.max_amount_minor)
        if filters.search:
            pattern = f"%{filters.search.strip()}%"
            stmt = stmt.where(
                or_(
                    TransactionModel.description.ilike(pattern),
                    TransactionModel.merchant_raw.ilike(pattern),
                    TransactionModel.merchant_norm.ilike(pattern),
                )
            )
        if filters.tag:
            normalized_tag = filters.tag.strip().lower()
            tag_exists = exists(
                select(TransactionTagModel.id).where(
                    TransactionTagModel.transaction_id == TransactionModel.id,
                    TransactionTagModel.tag == normalized_tag,
                )
            )
            stmt = stmt.where(tag_exists)

        if cursor_occurred_at is not None and cursor_id is not None:
            stmt = stmt.where(
                or_(
                    TransactionModel.occurred_at < cursor_occurred_at,
                    and_(
                        TransactionModel.occurred_at == cursor_occurred_at,
                        TransactionModel.id < cursor_id,
                    ),
                )
            )

        stmt = stmt.order_by(
            TransactionModel.occurred_at.desc(),
            TransactionModel.id.desc(),
        ).limit(limit + 1)

        result = await self._session.execute(stmt)
        rows = list(result.scalars().all())
        has_more = len(rows) > limit
        page_rows = rows[:limit]

        tags_map, splits_map = await self._load_relations([r.id for r in page_rows])
        items = [
            _to_transaction(
                r,
                tags=tags_map.get(r.id, []),
                splits=splits_map.get(r.id, []),
            )
            for r in page_rows
        ]
        return items, has_more

    async def get_for_user(self, user_id: UUID, transaction_id: UUID) -> Transaction | None:
        stmt = (
            select(TransactionModel).where(
                TransactionModel.id == transaction_id,
                TransactionModel.user_id == user_id,
            )
            # Always the committed row, never a copy this session read earlier.
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None
        tags_map, splits_map = await self._load_relations([model.id])
        return _to_transaction(
            model,
            tags=tags_map.get(model.id, []),
            splits=splits_map.get(model.id, []),
        )

    async def list_for_import_batch(self, user_id: UUID, batch_id: UUID) -> list[Transaction]:
        """Every transaction an import batch created, oldest first (user-scoped)."""
        stmt = (
            select(TransactionModel)
            .where(
                TransactionModel.user_id == user_id,
                TransactionModel.import_batch_id == batch_id,
            )
            .order_by(TransactionModel.occurred_at.asc(), TransactionModel.id.asc())
        )
        models = list((await self._session.execute(stmt)).scalars().all())
        if not models:
            return []
        ids = [m.id for m in models]
        tags_map: dict[UUID, list[str]] = {}
        splits_map: dict[UUID, list[TransactionSplit]] = {}
        for start in range(0, len(ids), 1000):  # stay far below driver bind-parameter limits
            tags_part, splits_part = await self._load_relations(ids[start : start + 1000])
            tags_map.update(tags_part)
            splits_map.update(splits_part)
        return [
            _to_transaction(m, tags=tags_map.get(m.id, []), splits=splits_map.get(m.id, []))
            for m in models
        ]

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        wallet_id: UUID,
        amount_minor: int,
        txn_type: TransactionType,
        category_id: UUID | None,
        merchant_raw: str | None,
        merchant_norm: str | None,
        description: str | None,
        occurred_at: datetime,
        source: TransactionSource,
        tags: list[str],
        splits: list[TransactionSplitInput],
    ) -> Transaction:
        direction = (
            TransferDirection.INFLOW.value
            if txn_type == TransactionType.INCOME
            else TransferDirection.OUTFLOW.value
        )
        model = TransactionModel(
            user_id=user_id,
            wallet_id=wallet_id,
            amount_minor=amount_minor,
            type=txn_type.value,
            direction=direction,
            category_id=category_id,
            merchant_raw=merchant_raw,
            merchant_norm=merchant_norm,
            description=description,
            occurred_at=occurred_at,
            source=source.value,
        )
        self._session.add(model)
        await self._session.flush()

        for tag in tags:
            self._session.add(
                TransactionTagModel(
                    user_id=user_id,
                    transaction_id=model.id,
                    tag=tag,
                )
            )

        for split in splits:
            self._session.add(
                TransactionSplitModel(
                    user_id=user_id,
                    transaction_id=model.id,
                    category_id=split.category_id,
                    amount_minor=split.amount_minor,
                    note=split.note,
                )
            )

        await self._session.commit()
        await self._session.refresh(model)
        tags_map, splits_map = await self._load_relations([model.id])
        return _to_transaction(
            model,
            tags=tags_map.get(model.id, []),
            splits=splits_map.get(model.id, []),
        )

    async def update_for_user(
        self,
        *,
        user_id: UUID,
        transaction_id: UUID,
        wallet_id: UUID | None = None,
        amount_minor: int | None = None,
        txn_type: TransactionType | None = None,
        category_id: UUID | None = None,
        clear_category: bool = False,
        merchant_raw: str | None = None,
        description: str | None = None,
        occurred_at: datetime | None = None,
        tags: list[str] | None = None,
        splits: list[TransactionSplitInput] | None = None,
    ) -> Transaction | None:
        stmt = select(TransactionModel).where(
            TransactionModel.id == transaction_id,
            TransactionModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None

        if wallet_id is not None:
            model.wallet_id = wallet_id
        if amount_minor is not None:
            model.amount_minor = amount_minor
        if txn_type is not None:
            model.type = txn_type.value
            model.direction = (
                TransferDirection.INFLOW.value
                if txn_type == TransactionType.INCOME
                else TransferDirection.OUTFLOW.value
            )
        if clear_category:
            model.category_id = None
        elif category_id is not None:
            model.category_id = category_id
        if merchant_raw is not None:
            model.merchant_raw = merchant_raw
        if description is not None:
            model.description = description
        if occurred_at is not None:
            model.occurred_at = occurred_at

        if tags is not None:
            await self._session.execute(
                delete(TransactionTagModel).where(
                    TransactionTagModel.transaction_id == model.id,
                    TransactionTagModel.user_id == user_id,
                )
            )
            for tag in tags:
                self._session.add(
                    TransactionTagModel(
                        user_id=user_id,
                        transaction_id=model.id,
                        tag=tag,
                    )
                )

        if splits is not None:
            await self._session.execute(
                delete(TransactionSplitModel).where(
                    TransactionSplitModel.transaction_id == model.id,
                    TransactionSplitModel.user_id == user_id,
                )
            )
            for split in splits:
                self._session.add(
                    TransactionSplitModel(
                        user_id=user_id,
                        transaction_id=model.id,
                        category_id=split.category_id,
                        amount_minor=split.amount_minor,
                        note=split.note,
                    )
                )

        await self._session.commit()
        await self._session.refresh(model)
        tags_map, splits_map = await self._load_relations([model.id])
        return _to_transaction(
            model,
            tags=tags_map.get(model.id, []),
            splits=splits_map.get(model.id, []),
        )

    async def delete_for_user(self, user_id: UUID, transaction_id: UUID) -> bool:
        stmt = delete(TransactionModel).where(
            TransactionModel.id == transaction_id,
            TransactionModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def delete_by_transfer_group(self, user_id: UUID, transfer_group_id: UUID) -> int:
        stmt = delete(TransactionModel).where(
            TransactionModel.user_id == user_id,
            TransactionModel.transfer_group_id == transfer_group_id,
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def get_by_transfer_group(
        self, user_id: UUID, transfer_group_id: UUID
    ) -> list[Transaction]:
        stmt = select(TransactionModel).where(
            TransactionModel.user_id == user_id,
            TransactionModel.transfer_group_id == transfer_group_id,
        )
        result = await self._session.execute(stmt)
        rows = list(result.scalars().all())
        return [_to_transaction(r) for r in rows]

    async def create_transfer(
        self,
        *,
        user_id: UUID,
        from_wallet_id: UUID,
        to_wallet_id: UUID,
        amount_minor: int,
        occurred_at: datetime,
        description: str | None,
    ) -> tuple[UUID, Transaction, Transaction]:
        transfer_group_id = uuid4()
        outflow = TransactionModel(
            user_id=user_id,
            wallet_id=from_wallet_id,
            amount_minor=amount_minor,
            type=TransactionType.TRANSFER.value,
            direction=TransferDirection.OUTFLOW.value,
            description=description,
            occurred_at=occurred_at,
            transfer_group_id=transfer_group_id,
            source=TransactionSource.MANUAL.value,
        )
        inflow = TransactionModel(
            user_id=user_id,
            wallet_id=to_wallet_id,
            amount_minor=amount_minor,
            type=TransactionType.TRANSFER.value,
            direction=TransferDirection.INFLOW.value,
            description=description,
            occurred_at=occurred_at,
            transfer_group_id=transfer_group_id,
            source=TransactionSource.MANUAL.value,
        )
        self._session.add_all([outflow, inflow])
        await self._session.commit()
        await self._session.refresh(outflow)
        await self._session.refresh(inflow)
        return transfer_group_id, _to_transaction(outflow), _to_transaction(inflow)

    async def get_existing_row_hashes(self, user_id: UUID, row_hashes: Sequence[str]) -> set[str]:
        if not row_hashes:
            return set()
        found: set[str] = set()
        chunk_size = 500
        for idx in range(0, len(row_hashes), chunk_size):
            chunk = list(row_hashes[idx : idx + chunk_size])
            stmt = select(TransactionModel.row_hash).where(
                TransactionModel.user_id == user_id,
                TransactionModel.row_hash.in_(chunk),
            )
            result = await self._session.execute(stmt)
            for row_hash in result.scalars().all():
                if row_hash is not None:
                    found.add(row_hash)
        return found

    async def create_many_for_user(
        self,
        *,
        user_id: UUID,
        items: Sequence[IngestedTransactionInput],
    ) -> list[Transaction]:
        if not items:
            return []

        now = datetime.now(UTC)
        txn_models: list[TransactionModel] = []
        tag_models: list[TransactionTagModel] = []
        tags_by_id: dict[UUID, list[str]] = {}

        for item in items:
            txn_id = uuid4()
            model = TransactionModel(
                id=txn_id,
                user_id=user_id,
                wallet_id=item.wallet_id,
                amount_minor=item.amount_minor,
                type=item.txn_type.value,
                direction=item.direction.value if item.direction is not None else None,
                transfer_group_id=item.transfer_group_id,
                category_id=item.category_id,
                merchant_raw=item.merchant_raw,
                merchant_norm=item.merchant_norm,
                description=item.description,
                occurred_at=item.occurred_at,
                source=item.source.value,
                import_batch_id=item.import_batch_id,
                row_hash=item.row_hash,
                created_at=now,
                updated_at=now,
            )
            txn_models.append(model)
            tags_by_id[txn_id] = list(item.tags)
            for tag in item.tags:
                tag_models.append(
                    TransactionTagModel(
                        user_id=user_id,
                        transaction_id=txn_id,
                        tag=tag,
                    )
                )

        # Inserting rows locks their wallets (foreign key) in insertion order. Take those locks in
        # wallet id order first, as WalletRepository.lock_for_user does, so that an import and a
        # transfer over the same wallets cannot deadlock. KEY SHARE lets imports run side by side.
        await self._session.execute(
            select(WalletModel.id)
            .where(
                WalletModel.user_id == user_id,
                WalletModel.id.in_({item.wallet_id for item in items}),
            )
            .order_by(WalletModel.id)
            .with_for_update(read=True, key_share=True)
        )
        self._session.add_all(txn_models)
        if tag_models:
            self._session.add_all(tag_models)
        await self._session.commit()

        return [
            _to_transaction(model, tags=tags_by_id.get(model.id, []), splits=[])
            for model in txn_models
        ]
