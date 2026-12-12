"""Background processing of an import batch: categorise in chunks, then analyse once.

An import stores its rows and returns. This service does the rest, in a worker (Celery) or
inline when no broker is configured:

1. Take the batch's processing lease (one conditional UPDATE; only the holder writes).
2. Categorise the batch's rows in chunks: one model call and one commit per chunk. Rows that
   already have a prediction are skipped, so a worker that died mid-batch resumes where it
   stopped and never writes a row twice. Progress (processed_rows) is stored per chunk, and
   the lease is renewed with it.
3. Once every row is categorised: insights and recurring detection in one pass, budget alerts
   per month for the categories the batch touched, one forecast-cache invalidation.
4. Mark the batch completed (or failed, with the error).

Every step is idempotent, so running a batch again after a crash is safe.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from uuid import UUID

from lumen_api.domain.entities import ImportBatchStatus, Transaction, TransactionType
from lumen_api.domain.repositories import ImportBatchRepository, TransactionRepository
from lumen_api.services.budget_service import BudgetService
from lumen_api.services.forecast_service import ForecastService
from lumen_api.services.insight_service import InsightService
from lumen_api.services.ml_service import MlService

logger = logging.getLogger("lumen_api.imports")

DEFAULT_CHUNK_SIZE = 256
DEFAULT_LEASE_SECONDS = 60


class ProcessOutcome(StrEnum):
    COMPLETED = "completed"
    ALREADY_DONE = "already_done"
    BUSY = "busy"  # another worker holds a live lease: retry after it expires
    NOT_FOUND = "not_found"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ProcessResult:
    outcome: ProcessOutcome
    processed_rows: int = 0
    categorised_now: int = 0
    insights_created: int = 0


class _LeaseLostError(Exception):
    pass


class ImportBatchProcessor:
    def __init__(
        self,
        *,
        import_batch_repo: ImportBatchRepository,
        transaction_repo: TransactionRepository,
        ml_service: MlService,
        insight_service: InsightService,
        budget_service: BudgetService,
        forecast_service: ForecastService,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        clock: Callable[[], datetime] | None = None,
        after_chunk: Callable[[int], None] | None = None,
    ) -> None:
        """``after_chunk(processed_rows)`` is a test hook: raising from it simulates a worker
        dying between chunks (it runs after the chunk is committed)."""
        if chunk_size < 1:
            raise ValueError("chunk_size must be >= 1")
        self._batches = import_batch_repo
        self._transactions = transaction_repo
        self._ml = ml_service
        self._insights = insight_service
        self._budgets = budget_service
        self._forecasts = forecast_service
        self._chunk_size = chunk_size
        self._lease = timedelta(seconds=lease_seconds)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._after_chunk = after_chunk

    async def process(self, *, user_id: UUID, batch_id: UUID, owner: str) -> ProcessResult:
        batch = await self._batches.get_for_user(user_id, batch_id)
        if batch is None:
            return ProcessResult(ProcessOutcome.NOT_FOUND)
        if batch.status in (ImportBatchStatus.COMPLETED, ImportBatchStatus.FAILED):
            return ProcessResult(ProcessOutcome.ALREADY_DONE, processed_rows=batch.processed_rows)

        now = self._clock()
        claimed = await self._batches.try_claim(
            user_id=user_id,
            batch_id=batch_id,
            owner=owner,
            now=now,
            lease_until=now + self._lease,
        )
        if not claimed:
            return ProcessResult(ProcessOutcome.BUSY, processed_rows=batch.processed_rows)

        try:
            return await self._run(user_id=user_id, batch_id=batch_id, owner=owner)
        except _LeaseLostError:
            logger.warning("Lost the lease on import batch %s; another worker took over.", batch_id)
            return ProcessResult(ProcessOutcome.BUSY)
        except Exception as exc:
            logger.exception("Import batch %s failed", batch_id)
            await self._batches.mark_failed(
                user_id=user_id,
                batch_id=batch_id,
                error_message=f"{type(exc).__name__}: {exc}",
                completed_at=self._clock(),
            )
            return ProcessResult(ProcessOutcome.FAILED)

    async def _run(self, *, user_id: UUID, batch_id: UUID, owner: str) -> ProcessResult:
        rows = await self._transactions.list_for_import_batch(user_id, batch_id)
        # Transfers are never categorised: they count as processed from the start.
        targets = [t for t in rows if t.type != TransactionType.TRANSFER]
        processed = len(rows) - len(targets)
        categorised_now = 0

        for start in range(0, len(targets), self._chunk_size):
            chunk = targets[start : start + self._chunk_size]
            done = await self._ml.predicted_txn_ids(user_id=user_id, txn_ids=[t.id for t in chunk])
            pending = [t for t in chunk if t.id not in done]
            if pending:
                await self._ml.categorize_many(user_id=user_id, transactions=pending)
                categorised_now += len(pending)
            processed += len(chunk)
            await self._progress(user_id, batch_id, owner, processed)
            if self._after_chunk is not None:
                self._after_chunk(processed)

        # Analysis reads the categories just written, so reload the rows.
        rows = await self._transactions.list_for_import_batch(user_id, batch_id)
        # Fresh lease for the analysis pass, which has no chunk boundaries to renew at.
        await self._progress(user_id, batch_id, owner, processed)
        insights = await self._insights.analyze_batch(user_id=user_id, transactions=rows)
        await self._progress(user_id, batch_id, owner, processed)
        await self._evaluate_budgets(user_id, rows)
        # Recompute the stored forecast off the request path (ADR-0015).
        await self._forecasts.request_refresh(user_id)

        await self._batches.mark_completed(
            user_id=user_id,
            batch_id=batch_id,
            completed_at=self._clock(),
            processed_rows=processed,
        )
        logger.info(
            "Import batch %s completed: %d rows, %d categorised now, %d insights",
            batch_id,
            processed,
            categorised_now,
            len(insights),
        )
        return ProcessResult(
            ProcessOutcome.COMPLETED,
            processed_rows=processed,
            categorised_now=categorised_now,
            insights_created=len(insights),
        )

    async def _progress(self, user_id: UUID, batch_id: UUID, owner: str, processed: int) -> None:
        ok = await self._batches.update_progress(
            user_id=user_id,
            batch_id=batch_id,
            owner=owner,
            processed_rows=processed,
            lease_until=self._clock() + self._lease,
        )
        if not ok:
            raise _LeaseLostError

    async def _evaluate_budgets(self, user_id: UUID, rows: list[Transaction]) -> None:
        """Budget alerts once per (month, categories) the batch touched, after categorisation."""
        by_month: dict[date, tuple[datetime, set[UUID]]] = {}
        for txn in rows:
            if txn.type == TransactionType.TRANSFER:
                continue
            cat_ids = {s.category_id for s in txn.splits if s.category_id is not None}
            if txn.category_id is not None:
                cat_ids.add(txn.category_id)
            if not cat_ids:
                continue
            key = date(txn.occurred_at.year, txn.occurred_at.month, 1)
            by_month.setdefault(key, (txn.occurred_at, set()))[1].update(cat_ids)
        for _month, (when, cat_ids) in sorted(by_month.items()):
            await self._budgets.evaluate_for_categories(
                user_id=user_id, category_ids=cat_ids, occurred_at=when
            )
