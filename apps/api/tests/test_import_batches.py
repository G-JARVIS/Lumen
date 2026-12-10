"""Async batch import (Phase 9b item 2): progress endpoint, crash resume, batch == sequential."""

from collections import Counter
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings
from lumen_api.domain.entities import Transaction, TransactionType
from lumen_api.domain.entities import TransactionSource as TransactionSourceKind
from lumen_api.ingestion import SimulatorSource
from lumen_api.ingestion.base import RawTransaction, TransactionSource
from lumen_api.repositories.category_repo import SqlAlchemyCategoryRepository
from lumen_api.repositories.import_batch_repo import SqlAlchemyImportBatchRepository
from lumen_api.repositories.models import (
    ImportBatchModel,
    InsightModel,
    MlPredictionModel,
    RecurringCandidateModel,
)
from lumen_api.repositories.transaction_repo import SqlAlchemyTransactionRepository
from lumen_api.repositories.user_repo import SqlAlchemyUserRepository
from lumen_api.repositories.wallet_repo import SqlAlchemyWalletRepository
from lumen_api.services.factories import (
    build_budget_service,
    build_forecast_service,
    build_insight_service,
    build_ml_service,
)
from lumen_api.services.import_processing_service import ImportBatchProcessor, ProcessOutcome
from lumen_api.services.ingestion_service import IngestionService

SETTINGS = Settings(jwt_secret_key="test-secret-key-for-lumen-pytest-only-32chars")


class _SimulatedWorkerDeath(BaseException):
    """Not an Exception: like SIGKILL, nothing in the processor gets to handle it."""


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Importer"},
    )
    assert reg.status_code == 201, reg.text
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


class _WithAnomalies:
    """Simulator rows plus a few deliberate anomalies (spike, duplicate charge, burst), so the
    batch-vs-sequential comparison exercises insight creation and the daily cap."""

    source_type = TransactionSourceKind.SIMULATOR

    def __init__(self, base: TransactionSource) -> None:
        self._base = base

    def fetch(self) -> Iterable[RawTransaction]:
        rows = list(self._base.fetch())
        expenses = [r for r in rows if r.txn_type == TransactionType.EXPENSE]
        top = Counter(r.merchant_raw for r in expenses).most_common(1)[0][0]
        typical = sorted(r.amount_minor for r in expenses if r.merchant_raw == top)
        median = typical[len(typical) // 2]
        last = max(r.occurred_at for r in rows)
        extra = [
            RawTransaction(last - timedelta(days=3), median * 15, TransactionType.EXPENSE, top),
            RawTransaction(
                last - timedelta(days=2), 249_900, TransactionType.EXPENSE, "POS/CROMA/MUMBAI"
            ),
            RawTransaction(
                last - timedelta(days=2, minutes=-3),
                249_900,
                TransactionType.EXPENSE,
                "POS/CROMA/MUMBAI",
            ),
        ]
        extra += [
            RawTransaction(
                last - timedelta(days=1, minutes=-5 * i),
                9_900 + i,
                TransactionType.EXPENSE,
                "UPI/BLINKIT/blinkit@upi",
            )
            for i in range(8)
        ]
        return rows + extra


async def _store_only_import(
    session: AsyncSession, email: str, days: int, *, with_anomalies: bool = False
) -> tuple[UUID, UUID]:
    """Import rows with no processing attached: the batch is left 'processing', as a worker
    would find it. Returns (user_id, batch_id)."""
    user = await SqlAlchemyUserRepository(session).create(
        email=email, password_hash="hashed", full_name="Batch"
    )
    service = IngestionService(
        transaction_repo=SqlAlchemyTransactionRepository(session),
        wallet_repo=SqlAlchemyWalletRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        import_batch_repo=SqlAlchemyImportBatchRepository(session),
    )
    source: TransactionSource = SimulatorSource(
        persona="salaried", days=days, start_date=date(2026, 6, 1), seed=11
    )
    if with_anomalies:
        source = _WithAnomalies(source)
    result = await service.ingest(user_id=user.id, source=source, auto_provision_demo_wallets=True)
    assert result.batch.status.value == "processing"
    return user.id, result.batch.id


def _processor(
    session: AsyncSession,
    *,
    chunk_size: int = 50,
    clock: Callable[[], datetime] | None = None,
    after_chunk: Callable[[int], None] | None = None,
) -> ImportBatchProcessor:
    return ImportBatchProcessor(
        import_batch_repo=SqlAlchemyImportBatchRepository(session),
        transaction_repo=SqlAlchemyTransactionRepository(session),
        ml_service=build_ml_service(session, SETTINGS, async_dispatcher=None),
        insight_service=build_insight_service(session, SETTINGS),
        budget_service=build_budget_service(session),
        forecast_service=build_forecast_service(session, SETTINGS),
        chunk_size=chunk_size,
        lease_seconds=120,
        clock=clock,
        after_chunk=after_chunk,
    )


async def _prediction_counts(session: AsyncSession, user_id: UUID) -> Counter[UUID]:
    rows = (
        await session.execute(
            select(MlPredictionModel.txn_id).where(MlPredictionModel.user_id == user_id)
        )
    ).scalars()
    return Counter(rows)


@pytest.mark.asyncio
async def test_import_returns_batch_and_progress_endpoint_is_user_scoped(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
) -> None:
    _, session_factory = test_app
    headers_a = await _register(client, "imports_a@example.in")
    headers_b = await _register(client, "imports_b@example.in")

    sim = await client.post(
        "/api/v1/demo/simulate",
        json={"days": 30, "persona": "salaried", "seed": 5},
        headers=headers_a,
    )
    assert sim.status_code == 202, sim.text
    batch_id = sim.json()["batch"]["id"]

    status_a = await client.get(f"/api/v1/imports/{batch_id}", headers=headers_a)
    assert status_a.status_code == 200, status_a.text
    body = status_a.json()
    # No broker in tests: the inline fallback has already finished the batch.
    assert body["status"] == "completed"
    assert body["imported_rows"] == sim.json()["imported_rows"] > 0
    assert body["processed_rows"] == body["imported_rows"]
    assert body["errors"] == []

    # User B cannot see A's batch; unknown ids are 404 too
    assert (await client.get(f"/api/v1/imports/{batch_id}", headers=headers_b)).status_code == 404
    missing = "00000000-0000-0000-0000-000000000001"
    assert (await client.get(f"/api/v1/imports/{missing}", headers=headers_a)).status_code == 404
    assert (await client.get(f"/api/v1/imports/{batch_id}")).status_code == 401

    # Every non-transfer row has exactly one prediction
    async with session_factory() as session:
        batch = await session.get(ImportBatchModel, UUID(batch_id))
        assert batch is not None
        user_a = batch.user_id
        rows = await SqlAlchemyTransactionRepository(session).list_for_import_batch(
            user_a, UUID(batch_id)
        )
        targets = {t.id for t in rows if t.type != TransactionType.TRANSFER}
        counts = await _prediction_counts(session, user_a)
        assert set(counts) == targets
        assert set(counts.values()) == {1}

    # Re-importing the same days is idempotent: nothing stored, batch completes at once
    again = await client.post(
        "/api/v1/demo/simulate",
        json={"days": 30, "persona": "salaried", "seed": 5},
        headers=headers_a,
    )
    assert again.status_code == 202
    assert again.json()["imported_rows"] == 0
    assert again.json()["batch"]["status"] == "completed"


@pytest.mark.asyncio
async def test_worker_death_mid_batch_resumes_without_duplicates(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    t0 = datetime.now(UTC)

    async with session_factory() as session:
        user_id, batch_id = await _store_only_import(session, "resume@example.in", days=60)

    def _die_after_two_chunks(processed: int) -> None:
        if processed >= 100:
            raise _SimulatedWorkerDeath

    # Worker 1 dies after committing two chunks of 50
    async with session_factory() as session:
        with pytest.raises(_SimulatedWorkerDeath):
            await _processor(session, clock=lambda: t0, after_chunk=_die_after_two_chunks).process(
                user_id=user_id, batch_id=batch_id, owner="worker-1"
            )

    async with session_factory() as session:
        batch = await session.get(ImportBatchModel, batch_id)
        assert batch is not None
        assert batch.status == "processing"
        assert batch.lease_owner == "worker-1"
        done_before = batch.processed_rows
        assert 100 <= done_before < batch.imported_rows
        counts = await _prediction_counts(session, user_id)
        assert set(counts.values()) == {1}
        predicted_before = len(counts)
        assert predicted_before > 0
        total_rows = batch.imported_rows

    # Worker 2 starts while worker 1's lease is still live: it must not touch the batch
    async with session_factory() as session:
        busy = await _processor(session, clock=lambda: t0 + timedelta(seconds=30)).process(
            user_id=user_id, batch_id=batch_id, owner="worker-2"
        )
        assert busy.outcome == ProcessOutcome.BUSY
        assert len(await _prediction_counts(session, user_id)) == predicted_before

    # After the lease lapses worker 2 resumes and finishes; only the remaining rows are new
    async with session_factory() as session:
        resumed = await _processor(session, clock=lambda: t0 + timedelta(seconds=121)).process(
            user_id=user_id, batch_id=batch_id, owner="worker-2"
        )
        assert resumed.outcome == ProcessOutcome.COMPLETED
        assert resumed.processed_rows == total_rows

    async with session_factory() as session:
        batch = await session.get(ImportBatchModel, batch_id)
        assert batch is not None
        assert batch.status == "completed"
        assert batch.processed_rows == total_rows
        assert batch.lease_owner is None
        rows = await SqlAlchemyTransactionRepository(session).list_for_import_batch(
            user_id, batch_id
        )
        targets = {t.id for t in rows if t.type != TransactionType.TRANSFER}
        counts = await _prediction_counts(session, user_id)
        assert set(counts) == targets  # every row categorised ...
        assert set(counts.values()) == {1}  # ... exactly once
        assert resumed.categorised_now == len(targets) - predicted_before
        insights_after = (
            await session.execute(
                select(func.count())
                .select_from(InsightModel)
                .where(InsightModel.user_id == user_id)
            )
        ).scalar_one()

    # A late duplicate delivery of the task is a no-op
    async with session_factory() as session:
        late = await _processor(session).process(
            user_id=user_id, batch_id=batch_id, owner="worker-3"
        )
        assert late.outcome == ProcessOutcome.ALREADY_DONE
        assert len(await _prediction_counts(session, user_id)) == len(targets)
        insights_again = (
            await session.execute(
                select(func.count())
                .select_from(InsightModel)
                .where(InsightModel.user_id == user_id)
            )
        ).scalar_one()
        assert insights_again == insights_after


def _row_key(t: Transaction) -> tuple[object, ...]:
    return (t.occurred_at, t.amount_minor, t.type.value, t.merchant_raw, t.description)


@pytest.mark.asyncio
async def test_batch_processing_matches_per_transaction_processing(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
) -> None:
    """The batched path gives the same predictions, categories, insights and recurring
    candidates as categorising each row and then analysing each expense one at a time."""
    _, session_factory = test_app
    async with session_factory() as session:
        user_a, batch_a = await _store_only_import(
            session, "batch_a@example.in", days=45, with_anomalies=True
        )
        user_b, batch_b = await _store_only_import(
            session, "batch_b@example.in", days=45, with_anomalies=True
        )

    async with session_factory() as session:
        result = await _processor(session, chunk_size=64).process(
            user_id=user_a, batch_id=batch_a, owner="batch"
        )
        assert result.outcome == ProcessOutcome.COMPLETED

    async with session_factory() as session:
        txn_repo = SqlAlchemyTransactionRepository(session)
        ml = build_ml_service(session, SETTINGS, async_dispatcher=None)
        insights = build_insight_service(session, SETTINGS)
        rows = await txn_repo.list_for_import_batch(user_b, batch_b)
        for t in rows:
            await ml.categorize_transaction(user_id=user_b, transaction_id=t.id)
        expenses = sorted(
            (t for t in rows if t.type == TransactionType.EXPENSE),
            key=lambda t: (t.occurred_at, str(t.id)),
        )
        for t in expenses:
            await insights.analyze_transaction(user_id=user_b, transaction_id=t.id)

    async def _snapshot(user_id: UUID, batch_id: UUID) -> dict[str, object]:
        async with session_factory() as session:
            txn_repo = SqlAlchemyTransactionRepository(session)
            cats = {
                c.id: c.name
                for c in await SqlAlchemyCategoryRepository(session).list_for_user(user_id)
            }
            rows = await txn_repo.list_for_import_batch(user_id, batch_id)
            key_by_id = {t.id: _row_key(t) for t in rows}
            preds = (
                await session.execute(
                    select(MlPredictionModel).where(MlPredictionModel.user_id == user_id)
                )
            ).scalars()
            insight_rows = (
                await session.execute(select(InsightModel).where(InsightModel.user_id == user_id))
            ).scalars()
            recurring = (
                await session.execute(
                    select(RecurringCandidateModel).where(
                        RecurringCandidateModel.user_id == user_id
                    )
                )
            ).scalars()
            return {
                "predictions": Counter(
                    (key_by_id[p.txn_id], p.predicted_label, p.band, str(p.confidence))
                    for p in preds
                ),
                "classification": Counter(
                    (
                        _row_key(t),
                        cats.get(t.category_id) if t.category_id else None,
                        t.needs_review,
                    )
                    for t in rows
                ),
                "insights": Counter(
                    (key_by_id[i.txn_id], i.type, i.severity) for i in insight_rows
                ),
                "recurring": sorted(
                    (r.merchant_norm, r.interval, r.amount_minor, r.status) for r in recurring
                ),
            }

    snap_a = await _snapshot(user_a, batch_a)
    snap_b = await _snapshot(user_b, batch_b)
    assert sum(snap_a["predictions"].values()) > 150  # type: ignore[attr-defined]
    assert snap_a["insights"], "expected the injected anomalies to produce insights"
    assert snap_a["recurring"], "expected recurring candidates"
    for key in ("predictions", "classification", "insights", "recurring"):
        assert snap_a[key] == snap_b[key], key


@pytest.mark.asyncio
async def test_celery_dispatch_and_inline_fallback_when_broker_is_down(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lumen_api.services import factories

    _, session_factory = test_app
    celery_settings = Settings(
        jwt_secret_key="test-secret-key-for-lumen-pytest-only-32chars", ml_celery_enabled=True
    )
    sent: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr(
        factories, "_celery_dispatch_import_batch", lambda u, b: sent.append((u, b))
    )
    async with session_factory() as session:
        user = await SqlAlchemyUserRepository(session).create(
            email="celery_dispatch@example.in", password_hash="hashed", full_name="C"
        )
        service = factories.build_ingestion_service(session, celery_settings)
        queued = await service.ingest(
            user_id=user.id,
            source=SimulatorSource(days=5, start_date=date(2026, 6, 1), seed=3),
            auto_provision_demo_wallets=True,
        )
        # Broker up: one task per batch, the request returns with the batch still processing
        assert sent == [(user.id, queued.batch.id)]
        assert queued.batch.status.value == "processing"

        def _broker_down(_u: UUID, _b: UUID) -> None:
            raise ConnectionError("redis unreachable")

        monkeypatch.setattr(factories, "_celery_dispatch_import_batch", _broker_down)
        service = factories.build_ingestion_service(session, celery_settings)
        inline = await service.ingest(
            user_id=user.id,
            source=SimulatorSource(days=5, start_date=date(2026, 7, 1), seed=4),
            auto_provision_demo_wallets=True,
        )
        # Broker down: processed inline before returning
        assert inline.batch.status.value == "completed"
        assert inline.batch.processed_rows == inline.imported_rows > 0
