import hashlib
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from lumen_api.domain.entities import (
    ImportBatch,
    IngestedTransactionInput,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from lumen_api.domain.entities import (
    TransactionSource as TransactionSourceKind,
)
from lumen_api.domain.errors import NotFoundError, ValidationError
from lumen_api.domain.repositories import (
    CategoryRepository,
    ImportBatchRepository,
    TransactionRepository,
    WalletRepository,
)
from lumen_api.ingestion.base import RawTransaction, TransactionSource

logger = logging.getLogger("lumen_api.imports")

#: Enqueue background processing of (user_id, batch_id); raises if the broker is unreachable.
BatchDispatcher = Callable[[UUID, UUID], None]
#: Process (user_id, batch_id) in this process (tests / no broker).
InlineBatchRunner = Callable[[UUID, UUID], Awaitable[object]]


@dataclass(frozen=True, slots=True)
class PreviewRow:
    occurred_at: datetime
    amount_minor: int
    type: TransactionType
    merchant_raw: str | None
    merchant_norm: str | None
    description: str | None
    row_hash: str
    is_duplicate: bool


@dataclass(frozen=True, slots=True)
class IngestionResult:
    batch: ImportBatch
    total_rows: int
    imported_rows: int
    duplicates_skipped: int
    transactions: list[Transaction]
    #: ``external_id`` of the raw row behind each entry of ``transactions`` (same order).
    created_external_ids: list[str | None] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class StagedCsvUpload:
    upload_id: UUID
    user_id: UUID
    filename: str | None
    content: str


class InMemoryCsvUploadStore:
    """User-scoped in-memory staging store for uploaded CSV statements."""

    def __init__(self) -> None:
        self._items: dict[UUID, StagedCsvUpload] = {}

    def save(self, *, user_id: UUID, filename: str | None, content: str) -> StagedCsvUpload:
        upload = StagedCsvUpload(
            upload_id=uuid4(),
            user_id=user_id,
            filename=filename,
            content=content,
        )
        self._items[upload.upload_id] = upload
        return upload

    def get_for_user(self, *, user_id: UUID, upload_id: UUID) -> StagedCsvUpload:
        item = self._items.get(upload_id)
        if item is None or item.user_id != user_id:
            raise NotFoundError(
                code="CSV_UPLOAD_NOT_FOUND",
                message="Uploaded CSV session not found.",
            )
        return item


def _normalize_merchant_raw(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = " ".join(raw.strip().split())
    return cleaned or None


def _normalize_merchant_norm(raw: str | None) -> str | None:
    cleaned = _normalize_merchant_raw(raw)
    if cleaned is None:
        return None
    parts = [p.strip() for p in cleaned.split("/") if p.strip()]
    if len(parts) >= 3 and parts[0].upper() in (
        "UPI",
        "POS",
        "NEFT",
        "IMPS",
        "ACH",
        "CASH",
    ):
        return parts[2].lower()
    return cleaned.lower()


def _normalize_occurred_at(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _compute_row_hash(
    *,
    user_id: UUID,
    wallet_id: UUID,
    occurred_at: datetime,
    amount_minor: int,
    txn_type: TransactionType,
    merchant_raw: str | None,
    description: str | None,
    external_id: str | None,
    occurrence_idx: int,
) -> str:
    payload = "|".join(
        [
            str(user_id),
            str(wallet_id),
            occurred_at.isoformat(),
            str(amount_minor),
            txn_type.value,
            merchant_raw or "",
            description or "",
            external_id or "",
            str(occurrence_idx),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_tags(tags: tuple[str, ...]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in tags:
        t = raw.strip().lower()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


class IngestionService:
    """Normalises, deduplicates and bulk-inserts rows under an ImportBatch, then hands the batch
    to background processing (categorise in chunks, then analyse once per batch).

    ``batch_dispatcher`` enqueues the batch (Celery); if it is absent or raises, the batch runs
    inline via ``inline_runner`` before ``ingest`` returns. With neither, rows are stored and
    the batch stays ``processing`` for a worker to pick up.
    """

    def __init__(
        self,
        *,
        transaction_repo: TransactionRepository,
        wallet_repo: WalletRepository,
        category_repo: CategoryRepository,
        import_batch_repo: ImportBatchRepository,
        batch_dispatcher: BatchDispatcher | None = None,
        inline_runner: InlineBatchRunner | None = None,
    ) -> None:
        self._transactions = transaction_repo
        self._wallets = wallet_repo
        self._categories = category_repo
        self._import_batches = import_batch_repo
        self._dispatch = batch_dispatcher
        self._inline = inline_runner

    async def get_batch(self, *, user_id: UUID, batch_id: UUID) -> ImportBatch:
        """One import batch with its progress; another user's batch is 'not found'."""
        batch = await self._import_batches.get_for_user(user_id, batch_id)
        if batch is None:
            raise NotFoundError(code="IMPORT_BATCH_NOT_FOUND", message="Import batch not found.")
        return batch

    async def _start_processing(self, user_id: UUID, batch_id: UUID) -> None:
        if self._dispatch is not None:
            try:
                self._dispatch(user_id, batch_id)
                return
            except Exception as exc:
                logger.warning(
                    "Could not enqueue import batch %s (%s); processing inline.", batch_id, exc
                )
        if self._inline is not None:
            await self._inline(user_id, batch_id)

    async def _provision_demo_wallets(self, user_id: UUID) -> list[Wallet]:
        specs: tuple[tuple[str, WalletType, int, int | None], ...] = (
            ("HDFC Savings", WalletType.BANK, 5000000, None),
            ("Google Pay UPI", WalletType.UPI, 1500000, None),
            ("HDFC Credit Card", WalletType.CREDIT_CARD, 0, 10000000),
            ("Cash", WalletType.CASH, 500000, None),
        )
        created: list[Wallet] = []
        for name, w_type, opening, credit_limit in specs:
            created.append(
                await self._wallets.create_for_user(
                    user_id=user_id,
                    name=name,
                    wallet_type=w_type,
                    currency="INR",
                    opening_balance_minor=opening,
                    credit_limit_minor=credit_limit,
                )
            )
        return created

    async def _resolve_wallets(
        self,
        *,
        user_id: UUID,
        default_wallet_id: UUID | None,
        auto_provision_demo_wallets: bool,
    ) -> tuple[Wallet, dict[str, Wallet]]:
        wallets = await self._wallets.list_for_user(user_id)
        if default_wallet_id is not None:
            for w in wallets:
                if w.id == default_wallet_id:
                    return w, {wl.type.value: wl for wl in wallets}
            raise NotFoundError(
                code="WALLET_NOT_FOUND",
                message="Wallet not found.",
            )

        if not wallets:
            if auto_provision_demo_wallets:
                wallets = await self._provision_demo_wallets(user_id)
            else:
                raise NotFoundError(
                    code="WALLET_NOT_FOUND",
                    message="No wallet found for user.",
                )

        by_type: dict[str, Wallet] = {}
        for w in wallets:
            if not w.is_archived and w.type.value not in by_type:
                by_type[w.type.value] = w
        fallback = next((w for w in wallets if not w.is_archived), wallets[0])
        return fallback, by_type

    async def _category_lookup(self, user_id: UUID) -> dict[str, UUID]:
        cats = await self._categories.list_for_user(user_id)
        return {c.name.strip().lower(): c.id for c in cats}

    def _prepare_rows(
        self,
        *,
        user_id: UUID,
        source_type: TransactionSourceKind,
        raw_items: list[RawTransaction],
        fallback_wallet: Wallet,
        wallets_by_type: dict[str, Wallet],
        force_single_wallet: bool,
        categories_by_name: dict[str, UUID],
    ) -> list[tuple[IngestedTransactionInput, str]]:
        """Normalise raw items and compute deterministic row_hashes."""
        occurrence_counts: Counter[tuple[object, ...]] = Counter()
        prepared: list[tuple[IngestedTransactionInput, str]] = []

        for raw in raw_items:
            if raw.amount_minor <= 0:
                raise ValidationError(
                    code="TRANSACTION_INVALID_AMOUNT",
                    message="Ingested transaction amount must be positive.",
                )
            occurred_at = _normalize_occurred_at(raw.occurred_at)
            merchant_raw = _normalize_merchant_raw(raw.merchant_raw)
            merchant_norm = _normalize_merchant_norm(raw.merchant_raw)
            description = _normalize_merchant_raw(raw.description)

            if force_single_wallet or not raw.wallet_hint:
                wallet = fallback_wallet
            else:
                wallet = wallets_by_type.get(raw.wallet_hint.strip().lower(), fallback_wallet)

            category_id = (
                categories_by_name.get(raw.category_hint.strip().lower())
                if raw.category_hint and source_type != TransactionSourceKind.SIMULATOR
                else None
            )

            base_key = (
                wallet.id,
                occurred_at.isoformat(),
                raw.amount_minor,
                raw.txn_type.value,
                merchant_raw or "",
                description or "",
                raw.external_id or "",
            )
            occ_idx = occurrence_counts[base_key]
            occurrence_counts[base_key] += 1

            row_hash = _compute_row_hash(
                user_id=user_id,
                wallet_id=wallet.id,
                occurred_at=occurred_at,
                amount_minor=raw.amount_minor,
                txn_type=raw.txn_type,
                merchant_raw=merchant_raw,
                description=description,
                external_id=raw.external_id,
                occurrence_idx=occ_idx,
            )

            item = IngestedTransactionInput(
                wallet_id=wallet.id,
                amount_minor=raw.amount_minor,
                txn_type=raw.txn_type,
                category_id=category_id,
                merchant_raw=merchant_raw,
                merchant_norm=merchant_norm,
                description=description,
                occurred_at=occurred_at,
                source=source_type,
                import_batch_id=UUID(int=0),
                row_hash=row_hash,
                tags=_normalize_tags(raw.tags),
            )
            prepared.append((item, row_hash))

        return prepared

    async def preview(
        self,
        *,
        user_id: UUID,
        source: TransactionSource,
        wallet_id: UUID,
        limit: int = 20,
    ) -> tuple[list[PreviewRow], int]:
        fallback_wallet, wallets_by_type = await self._resolve_wallets(
            user_id=user_id,
            default_wallet_id=wallet_id,
            auto_provision_demo_wallets=False,
        )
        raw_items = list(source.fetch())
        total_rows = len(raw_items)
        cats = await self._category_lookup(user_id)
        prepared = self._prepare_rows(
            user_id=user_id,
            source_type=source.source_type,
            raw_items=raw_items[:limit],
            fallback_wallet=fallback_wallet,
            wallets_by_type=wallets_by_type,
            force_single_wallet=True,
            categories_by_name=cats,
        )
        candidate_hashes = [h for _, h in prepared]
        existing_hashes = await self._transactions.get_existing_row_hashes(
            user_id, candidate_hashes
        )

        rows = [
            PreviewRow(
                occurred_at=item.occurred_at,
                amount_minor=item.amount_minor,
                type=item.txn_type,
                merchant_raw=item.merchant_raw,
                merchant_norm=item.merchant_norm,
                description=item.description,
                row_hash=row_hash,
                is_duplicate=row_hash in existing_hashes,
            )
            for item, row_hash in prepared
        ]
        return rows, total_rows

    async def ingest(
        self,
        *,
        user_id: UUID,
        source: TransactionSource,
        default_wallet_id: UUID | None = None,
        filename: str | None = None,
        auto_provision_demo_wallets: bool = False,
    ) -> IngestionResult:
        fallback_wallet, wallets_by_type = await self._resolve_wallets(
            user_id=user_id,
            default_wallet_id=default_wallet_id,
            auto_provision_demo_wallets=auto_provision_demo_wallets,
        )
        raw_items = list(source.fetch())
        total_rows = len(raw_items)
        batch = await self._import_batches.create_for_user(
            user_id=user_id,
            source=source.source_type,
            filename=filename,
            total_rows=total_rows,
        )

        try:
            cats = await self._category_lookup(user_id)
            prepared = self._prepare_rows(
                user_id=user_id,
                source_type=source.source_type,
                raw_items=raw_items,
                fallback_wallet=fallback_wallet,
                wallets_by_type=wallets_by_type,
                force_single_wallet=default_wallet_id is not None,
                categories_by_name=cats,
            )
            candidate_hashes = [h for _, h in prepared]
            existing_hashes = await self._transactions.get_existing_row_hashes(
                user_id, candidate_hashes
            )

            seen_in_batch: set[str] = set()
            to_insert: list[IngestedTransactionInput] = []
            inserted_external_ids: list[str | None] = []
            for (item, row_hash), raw in zip(prepared, raw_items, strict=True):
                if row_hash in existing_hashes or row_hash in seen_in_batch:
                    continue
                seen_in_batch.add(row_hash)
                inserted_external_ids.append(raw.external_id)
                item.source = source.source_type
                item.import_batch_id = batch.id
                to_insert.append(item)

            created = await self._transactions.create_many_for_user(
                user_id=user_id,
                items=to_insert,
            )
            if created:
                await self._import_batches.mark_imported(
                    user_id=user_id, batch_id=batch.id, imported_rows=len(created)
                )
            else:
                await self._import_batches.mark_completed(
                    user_id=user_id,
                    batch_id=batch.id,
                    imported_rows=0,
                    processed_rows=0,
                    completed_at=datetime.now(UTC),
                )
        except Exception as exc:
            await self._import_batches.mark_failed(
                user_id=user_id,
                batch_id=batch.id,
                error_message=str(exc),
                completed_at=datetime.now(UTC),
            )
            raise

        if created:
            # Processing failures are recorded on the batch (status failed + error), never raised
            # here: the rows are already stored and the import itself succeeded.
            await self._start_processing(user_id, batch.id)
        final_batch = await self._import_batches.get_for_user(user_id, batch.id) or batch
        return IngestionResult(
            batch=final_batch,
            total_rows=total_rows,
            imported_rows=len(created),
            duplicates_skipped=total_rows - len(created),
            transactions=created,
            created_external_ids=inserted_external_ids,
        )
