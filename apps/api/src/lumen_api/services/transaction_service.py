import base64
from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID

from lumen_api.domain.entities import (
    Transaction,
    TransactionFilter,
    TransactionPage,
    TransactionSource,
    TransactionSplitInput,
    TransactionType,
    Wallet,
)
from lumen_api.domain.errors import ConflictError, NotFoundError, ValidationError
from lumen_api.domain.events import (
    EventBus,
    TransactionCreated,
    TransactionDeleted,
    TransactionUpdated,
)
from lumen_api.domain.repositories import (
    CategoryRepository,
    TransactionPredictionReader,
    TransactionRepository,
    WalletRepository,
)
from lumen_api.services.wallet_service import compute_wallet_with_balance, ensure_not_blocked


def _encode_cursor(occurred_at: datetime, txn_id: UUID) -> str:
    raw = f"{occurred_at.isoformat()}|{txn_id}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        ts_str, id_str = raw.split("|", 1)
        dt = datetime.fromisoformat(ts_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt, UUID(id_str)
    except Exception as exc:
        raise ValidationError(
            code="INVALID_CURSOR",
            message="Invalid pagination cursor.",
        ) from exc


def _signed(txn_type: TransactionType, amount_minor: int) -> int:
    return amount_minor if txn_type == TransactionType.INCOME else -amount_minor


def _normalize_tags(tags: list[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []
    for raw in tags:
        tag = raw.strip().lower()
        if tag and tag not in seen:
            seen.add(tag)
            normalized.append(tag)
    return normalized


class TransactionService:
    """Application service for ledger transactions, tags, splits, and domain events."""

    def __init__(
        self,
        *,
        transaction_repo: TransactionRepository,
        wallet_repo: WalletRepository,
        category_repo: CategoryRepository,
        event_bus: EventBus | None = None,
        prediction_reader: TransactionPredictionReader | None = None,
    ) -> None:
        self._transactions = transaction_repo
        self._wallets = wallet_repo
        self._categories = category_repo
        self._event_bus = event_bus
        self._predictions = prediction_reader

    async def _attach_predictions(self, user_id: UUID, txns: list[Transaction]) -> None:
        """Attach each transaction's latest prediction (one batched, user-scoped query)."""
        if self._predictions is None or not txns:
            return
        latest = await self._predictions.get_latest_predictions_for_txns(
            user_id, [t.id for t in txns]
        )
        for txn in txns:
            txn.prediction = latest.get(txn.id)

    async def _lock_wallets(self, user_id: UUID, wallet_ids: set[UUID]) -> dict[UUID, Wallet]:
        """Lock the wallets a write is about to change, until that write commits, so that no other
        request can spend the same money between the overdraft check and the write."""
        wallets = await self._wallets.lock_for_user(user_id, wallet_ids)
        if len(wallets) < len(wallet_ids):
            raise NotFoundError(code="WALLET_NOT_FOUND", message="Wallet not found.")
        return wallets

    async def _ensure_not_overdrawn(
        self, user_id: UUID, locked: dict[UUID, Wallet], changes: dict[UUID, int]
    ) -> None:
        """Refuse balance changes (wallet -> signed paise) that a no-overdraft wallet forbids."""
        for wallet_id, change in changes.items():
            wallet = locked[wallet_id]
            if wallet.allow_overdraft or change >= 0:
                continue
            ledger_sum = await self._wallets.get_signed_ledger_sum(user_id, wallet_id)
            current = compute_wallet_with_balance(wallet, ledger_sum)
            ensure_not_blocked(current, current.balance_minor + change)

    async def _validate_category(self, user_id: UUID, category_id: UUID | None) -> None:
        if category_id is None:
            return
        cat = await self._categories.get_accessible(user_id, category_id)
        if cat is None:
            raise NotFoundError(
                code="CATEGORY_NOT_FOUND",
                message="Category not found.",
            )

    async def _validate_splits(
        self,
        *,
        user_id: UUID,
        total_amount_minor: int,
        splits: list[TransactionSplitInput],
    ) -> None:
        if not splits:
            return
        split_sum = 0
        for split in splits:
            if split.amount_minor <= 0:
                raise ValidationError(
                    code="TRANSACTION_INVALID_SPLIT_AMOUNT",
                    message="Each split amount must be positive.",
                )
            await self._validate_category(user_id, split.category_id)
            split_sum += split.amount_minor
        if split_sum != total_amount_minor:
            raise ValidationError(
                code="TRANSACTION_SPLIT_SUM_MISMATCH",
                message="Sum of split amounts must equal the transaction amount.",
            )

    async def list_transactions(
        self,
        *,
        user_id: UUID,
        filters: TransactionFilter,
        cursor: str | None = None,
        limit: int = 20,
    ) -> TransactionPage:
        cursor_occurred_at: datetime | None = None
        cursor_id: UUID | None = None
        if cursor is not None:
            cursor_occurred_at, cursor_id = _decode_cursor(cursor)

        items, has_more = await self._transactions.list_for_user(
            user_id=user_id,
            filters=filters,
            cursor_occurred_at=cursor_occurred_at,
            cursor_id=cursor_id,
            limit=limit,
        )
        next_cursor = (
            _encode_cursor(items[-1].occurred_at, items[-1].id) if has_more and items else None
        )
        await self._attach_predictions(user_id, items)
        return TransactionPage(items=items, next_cursor=next_cursor, has_more=has_more)

    async def get_transaction(self, *, user_id: UUID, transaction_id: UUID) -> Transaction:
        txn = await self._transactions.get_for_user(user_id, transaction_id)
        if txn is None:
            raise NotFoundError(
                code="TRANSACTION_NOT_FOUND",
                message="Transaction not found.",
            )
        await self._attach_predictions(user_id, [txn])
        return txn

    async def create_transaction(
        self,
        *,
        user_id: UUID,
        wallet_id: UUID,
        amount_minor: int,
        txn_type: TransactionType,
        category_id: UUID | None = None,
        merchant_raw: str | None = None,
        description: str | None = None,
        occurred_at: datetime | None = None,
        source: TransactionSource = TransactionSource.MANUAL,
        tags: list[str] | None = None,
        splits: list[TransactionSplitInput] | None = None,
    ) -> Transaction:
        if txn_type == TransactionType.TRANSFER:
            raise ValidationError(
                code="TRANSACTION_USE_TRANSFER_ENDPOINT",
                message="Transfers must be created via POST /wallets/{id}/transfer.",
            )
        if amount_minor <= 0:
            raise ValidationError(
                code="TRANSACTION_INVALID_AMOUNT",
                message="Transaction amount must be positive.",
            )

        wallet = await self._wallets.get_for_user(user_id, wallet_id)
        if wallet is None:
            raise NotFoundError(
                code="WALLET_NOT_FOUND",
                message="Wallet not found.",
            )

        await self._validate_category(user_id, category_id)
        split_inputs = splits or []
        await self._validate_splits(
            user_id=user_id,
            total_amount_minor=amount_minor,
            splits=split_inputs,
        )

        locked = await self._lock_wallets(user_id, {wallet_id})
        await self._ensure_not_overdrawn(
            user_id, locked, {wallet_id: _signed(txn_type, amount_minor)}
        )

        cleaned_merchant = merchant_raw.strip() if merchant_raw else None
        normalized_tags = _normalize_tags(tags or [])
        effective_at = occurred_at or datetime.now(UTC)

        txn = await self._transactions.create_for_user(
            user_id=user_id,
            wallet_id=wallet_id,
            amount_minor=amount_minor,
            txn_type=txn_type,
            category_id=category_id,
            merchant_raw=cleaned_merchant,
            merchant_norm=cleaned_merchant.lower() if cleaned_merchant else None,
            description=description,
            occurred_at=effective_at,
            source=source,
            tags=normalized_tags,
            splits=split_inputs,
        )

        if self._event_bus is not None:
            split_cats = tuple(s.category_id for s in txn.splits if s.category_id is not None)
            await self._event_bus.publish(
                TransactionCreated(
                    user_id=user_id,
                    transaction_id=txn.id,
                    wallet_id=txn.wallet_id,
                    amount_minor=txn.amount_minor,
                    type=txn.type,
                    category_id=txn.category_id,
                    occurred_at=txn.occurred_at,
                    split_category_ids=split_cats,
                )
            )
            refreshed = await self._transactions.get_for_user(user_id, txn.id)
            if refreshed is not None:
                txn = refreshed
        await self._attach_predictions(user_id, [txn])
        return txn

    async def update_transaction(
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
    ) -> Transaction:
        existing = await self.get_transaction(user_id=user_id, transaction_id=transaction_id)

        if existing.type == TransactionType.TRANSFER:
            if (
                txn_type is not None
                or wallet_id is not None
                or amount_minor is not None
                or splits is not None
            ):
                raise ValidationError(
                    code="TRANSFER_IMMUTABLE_LEDGER",
                    message="Transfer amount, type, wallet, and splits cannot be modified.",
                )
        elif txn_type == TransactionType.TRANSFER:
            raise ValidationError(
                code="TRANSACTION_USE_TRANSFER_ENDPOINT",
                message="Cannot convert a regular transaction into a transfer.",
            )

        if amount_minor is not None and amount_minor <= 0:
            raise ValidationError(
                code="TRANSACTION_INVALID_AMOUNT",
                message="Transaction amount must be positive.",
            )

        if wallet_id is not None:
            wallet = await self._wallets.get_for_user(user_id, wallet_id)
            if wallet is None:
                raise NotFoundError(
                    code="WALLET_NOT_FOUND",
                    message="Wallet not found.",
                )

        if not clear_category and category_id is not None:
            await self._validate_category(user_id, category_id)

        effective_amount = amount_minor if amount_minor is not None else existing.amount_minor
        if splits is not None:
            await self._validate_splits(
                user_id=user_id,
                total_amount_minor=effective_amount,
                splits=splits,
            )
        elif amount_minor is not None and existing.splits:
            existing_split_sum = sum(s.amount_minor for s in existing.splits)
            if existing_split_sum != amount_minor:
                raise ValidationError(
                    code="TRANSACTION_SPLIT_SUM_MISMATCH",
                    message="Updating amount requires updating splits to match the new total.",
                )

        moves_money = any(v is not None for v in (amount_minor, txn_type, wallet_id))
        if existing.type != TransactionType.TRANSFER and moves_money:
            target_id = wallet_id or existing.wallet_id
            locked = await self._lock_wallets(user_id, {existing.wallet_id, target_id})
            # Everything above, and the change worked out below, assume the row as first read.
            current = await self._transactions.get_for_user(user_id, transaction_id)
            if current is None or (current.wallet_id, current.type, current.amount_minor) != (
                existing.wallet_id,
                existing.type,
                existing.amount_minor,
            ):
                raise ConflictError(
                    code="TRANSACTION_CHANGED",
                    message="This transaction was just changed by another request. "
                    "Reload it and try again.",
                )
            changes: defaultdict[UUID, int] = defaultdict(int)
            changes[existing.wallet_id] -= _signed(existing.type, existing.amount_minor)
            changes[target_id] += _signed(txn_type or existing.type, effective_amount)
            await self._ensure_not_overdrawn(user_id, locked, changes)

        normalized_tags = _normalize_tags(tags) if tags is not None else None
        prev_split_cats = tuple(s.category_id for s in existing.splits if s.category_id is not None)

        updated = await self._transactions.update_for_user(
            user_id=user_id,
            transaction_id=transaction_id,
            wallet_id=wallet_id,
            amount_minor=amount_minor,
            txn_type=txn_type,
            category_id=category_id,
            clear_category=clear_category,
            merchant_raw=merchant_raw.strip() if merchant_raw is not None else None,
            description=description,
            occurred_at=occurred_at,
            tags=normalized_tags,
            splits=splits,
        )
        if updated is None:
            raise NotFoundError(
                code="TRANSACTION_NOT_FOUND",
                message="Transaction not found.",
            )

        if self._event_bus is not None:
            new_split_cats = tuple(
                s.category_id for s in updated.splits if s.category_id is not None
            )
            desc_changed = (updated.description != existing.description) or (
                updated.merchant_raw != existing.merchant_raw
            )
            await self._event_bus.publish(
                TransactionUpdated(
                    user_id=user_id,
                    transaction_id=updated.id,
                    wallet_id=updated.wallet_id,
                    amount_minor=updated.amount_minor,
                    type=updated.type,
                    category_id=updated.category_id,
                    occurred_at=updated.occurred_at,
                    split_category_ids=new_split_cats,
                    previous_category_id=existing.category_id,
                    previous_occurred_at=existing.occurred_at,
                    previous_split_category_ids=prev_split_cats,
                    description_changed=desc_changed,
                )
            )
            refreshed = await self._transactions.get_for_user(user_id, updated.id)
            if refreshed is not None:
                updated = refreshed
        await self._attach_predictions(user_id, [updated])
        return updated

    async def delete_transaction(self, *, user_id: UUID, transaction_id: UUID) -> None:
        existing = await self.get_transaction(user_id=user_id, transaction_id=transaction_id)

        if existing.transfer_group_id is not None:
            await self._transactions.delete_by_transfer_group(user_id, existing.transfer_group_id)
        else:
            deleted = await self._transactions.delete_for_user(user_id, transaction_id)
            if not deleted:
                raise NotFoundError(
                    code="TRANSACTION_NOT_FOUND",
                    message="Transaction not found.",
                )

        if self._event_bus is not None:
            split_cats = tuple(s.category_id for s in existing.splits if s.category_id is not None)
            await self._event_bus.publish(
                TransactionDeleted(
                    user_id=user_id,
                    transaction_id=existing.id,
                    wallet_id=existing.wallet_id,
                    amount_minor=existing.amount_minor,
                    type=existing.type,
                    category_id=existing.category_id,
                    occurred_at=existing.occurred_at,
                    split_category_ids=split_cats,
                )
            )
