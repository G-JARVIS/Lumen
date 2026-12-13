"""Celery task that processes an import batch (see services/import_processing_service.py).

Crash safety: the task is acknowledged only after it finishes (``acks_late``) and is re-queued
if the worker process dies (``reject_on_worker_lost``). On start-up each worker also re-enqueues
batches still marked ``processing`` (``resume_unfinished_import_batches``). A re-run that finds
another worker's live lease waits (polling) until that lease lapses; one that finds the batch
finished does nothing. Rows that already have a prediction are skipped, so a resumed batch
never writes a row twice.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from typing import Any
from uuid import UUID, uuid4

from lumen_api.core.config import get_settings
from lumen_api.core.database import create_isolated_session_factory
from lumen_api.workers.celery_app import celery_app
from lumen_api.workers.ml_tasks import request_model_monitoring

logger = logging.getLogger("lumen_api.imports")

_BUSY_POLL_SECONDS = 5


def _owner_token() -> str:
    """Unique per task run. A restarted container can reuse the same hostname and PID, so those
    alone could let a new process silently adopt a dead worker's lease."""
    return f"{socket.gethostname()[:30]}-{os.getpid()}-{uuid4().hex[:12]}"


async def _run_process_import_batch(user_id: UUID, batch_id: UUID) -> dict[str, Any]:
    from lumen_api.services.factories import (
        build_import_batch_processor,
        warmup_categorizer_from_registry,
    )

    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            bundle = await warmup_categorizer_from_registry(session, settings)
            processor = build_import_batch_processor(session, settings, categorizer_bundle=bundle)
            result = await processor.process(
                user_id=user_id, batch_id=batch_id, owner=_owner_token()
            )
            return {
                "outcome": result.outcome.value,
                "processed_rows": result.processed_rows,
                "categorised_now": result.categorised_now,
                "insights_created": result.insights_created,
            }
    finally:
        await engine.dispose()


@celery_app.task(  # type: ignore[untyped-decorator]
    name="lumen.ingestion.process_import_batch",
    bind=True,
    acks_late=True,
    reject_on_worker_lost=True,
    max_retries=10,
)
def process_import_batch_task(self: Any, user_id: str, batch_id: str) -> dict[str, Any]:
    """Categorise an import batch in chunks, then run insights/recurring/budgets once."""
    lease = get_settings().import_lease_seconds
    deadline = time.monotonic() + 3 * lease
    while True:
        result = asyncio.run(_run_process_import_batch(UUID(user_id), UUID(batch_id)))
        if result["outcome"] != "busy":
            if result["categorised_now"]:
                request_model_monitoring()
            return result
        # Another worker holds a live lease, or held it when it died. Wait here for it to lapse:
        # a countdown retry on the Redis broker was measured to fire minutes late.
        if time.monotonic() >= deadline:
            raise self.retry(countdown=lease)
        time.sleep(_BUSY_POLL_SECONDS)


async def _list_unfinished() -> list[tuple[UUID, UUID]]:
    from lumen_api.repositories.import_batch_repo import SqlAlchemyImportBatchRepository

    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            batches = await SqlAlchemyImportBatchRepository(session).list_unfinished()
            return [(b.user_id, b.id) for b in batches]
    finally:
        await engine.dispose()


def resume_unfinished_import_batches() -> int:
    """Worker start-up: re-enqueue every batch still processing (idempotent). Returns count."""
    pending = asyncio.run(_list_unfinished())
    for user_id, batch_id in pending:
        process_import_batch_task.delay(str(user_id), str(batch_id))
    if pending:
        logger.info("Re-enqueued %d unfinished import batch(es)", len(pending))
    return len(pending)
