"""Insight analysis runs only after categorisation (Celery chain and inline fallback)."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from celery.canvas import _chain  # type: ignore[import-untyped]
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings, get_settings
from lumen_api.repositories.models import CategoryModel, InsightModel, TransactionModel
from lumen_api.services.factories import build_insight_service
from lumen_api.workers import ml_tasks

CATEGORIZE = "lumen.ml.categorize_transaction"
ANALYZE = "lumen.ml.analyze_transaction_insights"


class _NoDisposeEngine:
    async def dispose(self) -> None:
        return None


async def _setup(
    client: AsyncClient,
    app: FastAPI,
    session_factory: async_sessionmaker[AsyncSession],
    email: str,
) -> tuple[dict[str, str], UUID, str]:
    async with session_factory() as session:
        if not (await session.execute(select(CategoryModel))).scalars().first():
            for name in ("Food & Dining", "Groceries", "Transport", "Shopping", "Others"):
                session.add(CategoryModel(name=name, is_system=True, user_id=None))
            await session.commit()
    app.dependency_overrides[get_settings] = lambda: Settings(
        jwt_secret_key="test-secret-key-for-lumen-pytest-only-32chars",
        ml_celery_enabled=True,  # Celery path: dispatchers enqueue instead of running inline
    )
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Order"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    w = await client.post(
        "/api/v1/wallets",
        json={"name": "UPI", "type": "upi", "currency": "INR", "opening_balance_minor": 9_000_000},
        headers=headers,
    )
    return headers, UUID(reg.json()["user"]["id"]), w.json()["id"]


async def _create_swiggy_history_and_spike(
    client: AsyncClient, headers: dict[str, str], wallet_id: str
) -> str:
    base = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)
    for i in range(7):  # 7 ordinary orders, one per day: merchant baseline >= min_merchant_txns
        r = await client.post(
            "/api/v1/transactions",
            json={
                "wallet_id": wallet_id,
                "amount_minor": 30_000 + (i % 5) * 2_000,
                "type": "expense",
                "merchant_raw": "SWIGGY",
                "occurred_at": (base + timedelta(days=i)).isoformat(),
            },
            headers=headers,
        )
        assert r.status_code == 201
    spike = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_id,
            "amount_minor": 500_000,
            "type": "expense",
            "merchant_raw": "SWIGGY",
            "occurred_at": (base + timedelta(days=8)).isoformat(),
        },
        headers=headers,
    )
    assert spike.status_code == 201
    return str(spike.json()["id"])


async def _category_name(
    session_factory: async_sessionmaker[AsyncSession], txn_id: str
) -> str | None:
    async with session_factory() as session:
        row = (
            await session.execute(
                select(CategoryModel.name)
                .join(TransactionModel, TransactionModel.category_id == CategoryModel.id)
                .where(TransactionModel.id == UUID(txn_id))
            )
        ).scalar_one_or_none()
    return row


async def _spike_insights(
    session_factory: async_sessionmaker[AsyncSession], txn_id: str
) -> list[InsightModel]:
    async with session_factory() as session:
        return list(
            (await session.execute(select(InsightModel).where(InsightModel.txn_id == UUID(txn_id))))
            .scalars()
            .all()
        )


@pytest.mark.asyncio
async def test_celery_path_delayed_categorisation_still_alerts_spike_in_real_category(
    client: AsyncClient,
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, session_factory = test_app
    broker: list[Any] = []  # chains "sent to the broker", not yet run by a worker
    monkeypatch.setattr(_chain, "apply_async", lambda self, *a, **k: broker.append(self))
    headers, user_id, wallet_id = await _setup(client, app, session_factory, "order_c@example.in")

    spike_id = await _create_swiggy_history_and_spike(client, headers, wallet_id)

    # Every new transaction enqueued exactly one chain: categorise THEN analyse
    assert len(broker) == 8
    assert all([s.task for s in ch.tasks] == [CATEGORIZE, ANALYZE] for ch in broker)
    # Categorisation is still pending (worker has not run): nothing categorised or analysed
    assert await _category_name(session_factory, spike_id) is None
    assert await _spike_insights(session_factory, spike_id) == []

    # The old race: analysing before categorisation sees "Others" and loses the spike
    async with session_factory() as session:
        early = await build_insight_service(session).analyze_transaction(
            user_id=user_id, transaction_id=UUID(spike_id)
        )
    assert early is None

    # Worker drains the queue in order, executing the real task bodies
    monkeypatch.setattr(
        ml_tasks,
        "create_isolated_session_factory",
        lambda: (_NoDisposeEngine(), session_factory),
    )
    runners: dict[str, Callable[..., Awaitable[str | None]]] = {
        CATEGORIZE: lambda uid, tid, force=False: ml_tasks._run_categorize_transaction(
            UUID(uid), UUID(tid), force=force
        ),
        ANALYZE: lambda uid, tid: ml_tasks._run_analyze_transaction_insights(UUID(uid), UUID(tid)),
    }
    executed: list[str] = []
    while broker:
        for sig in broker.pop(0).tasks:
            executed.append(sig.task)
            await runners[sig.task](*sig.args, **sig.kwargs)
    assert executed == [CATEGORIZE, ANALYZE] * 8

    assert await _category_name(session_factory, spike_id) == "Food & Dining"
    insights = await _spike_insights(session_factory, spike_id)
    assert [i.type for i in insights] == ["anomaly_amount_spike"]
    assert any("your usual" in r for r in insights[0].payload["reasons"])
    print(f"\nCelery path: {executed[:4]}...; reasons={insights[0].payload['reasons']}")


@pytest.mark.asyncio
async def test_broker_down_inline_fallback_keeps_categorise_then_analyse_order(
    client: AsyncClient,
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, session_factory = test_app

    def _broker_down(self: Any, *a: Any, **k: Any) -> None:
        raise ConnectionError("broker unavailable")

    monkeypatch.setattr(_chain, "apply_async", _broker_down)
    headers, _user_id, wallet_id = await _setup(client, app, session_factory, "order_i@example.in")

    spike_id = await _create_swiggy_history_and_spike(client, headers, wallet_id)

    assert await _category_name(session_factory, spike_id) == "Food & Dining"
    insights = await _spike_insights(session_factory, spike_id)
    assert [i.type for i in insights] == ["anomaly_amount_spike"]
