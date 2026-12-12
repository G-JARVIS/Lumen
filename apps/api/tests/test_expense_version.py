"""The expense version token: every write to the data a forecast uses must change it, and reads
must skip the history only while it is unchanged (ADR-0015 amendment)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings
from lumen_api.domain.forecasting import forecast_input_hash
from lumen_api.repositories.analytics_repo import SqlAlchemyAnalyticsRepository
from lumen_api.repositories.forecast_snapshot_repo import SqlAlchemyForecastSnapshotRepository
from lumen_api.repositories.models import (
    BudgetModel,
    CategoryModel,
    TransactionModel,
    TransactionSplitModel,
    UserModel,
    WalletModel,
)
from lumen_api.services.factories import build_forecast_service, forecast_model_version
from lumen_api.services.forecast_cache import InMemoryForecastCache

App = tuple[FastAPI, async_sessionmaker[AsyncSession]]
WHEN = datetime(2026, 12, 1, 10, tzinfo=UTC)


def _txn(user_id: UUID, wallet_id: UUID, category_id: UUID, **over: Any) -> TransactionModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "user_id": user_id,
        "wallet_id": wallet_id,
        "category_id": category_id,
        "amount_minor": 10_000,
        "type": "expense",
        "occurred_at": WHEN,
    }
    return TransactionModel(**{**values, **over})


class World:
    """One user with two wallets, two categories, two expenses (one split), and a bystander."""

    def __init__(self) -> None:
        self.user, self.other = uuid4(), uuid4()
        self.wallet, self.wallet2, self.other_wallet = uuid4(), uuid4(), uuid4()
        self.cat, self.cat2, self.other_cat = uuid4(), uuid4(), uuid4()
        self.plain, self.split_txn, self.split = uuid4(), uuid4(), uuid4()

    async def create(self, session: AsyncSession) -> None:
        for uid, name in ((self.user, "a"), (self.other, "b")):
            session.add(UserModel(id=uid, email=f"{name}@example.com", password_hash="x"))
        await session.flush()
        for wid, uid in (
            (self.wallet, self.user),
            (self.wallet2, self.user),
            (self.other_wallet, self.other),
        ):
            session.add(WalletModel(id=wid, user_id=uid, name=str(wid), type="bank"))
        for cid, uid in (
            (self.cat, self.user),
            (self.cat2, self.user),
            (self.other_cat, self.other),
        ):
            session.add(CategoryModel(id=cid, user_id=uid, name=str(cid)))
        await session.flush()
        session.add(_txn(self.user, self.wallet, self.cat, id=self.plain))
        session.add(_txn(self.user, self.wallet2, self.cat, id=self.split_txn))
        session.add(_txn(self.other, self.other_wallet, self.other_cat))
        await session.flush()
        session.add(
            TransactionSplitModel(
                id=self.split,
                user_id=self.user,
                transaction_id=self.split_txn,
                category_id=self.cat2,
                amount_minor=10_000,
            )
        )
        await session.commit()


async def _insert(s: AsyncSession, w: World) -> None:
    s.add(_txn(w.user, w.wallet, w.cat2))


async def _orm_category_change(s: AsyncSession, w: World) -> None:
    txn = await s.get(TransactionModel, w.plain)
    assert txn is not None
    txn.category_id = w.cat2


async def _add_split(s: AsyncSession, w: World) -> None:
    s.add(
        TransactionSplitModel(
            user_id=w.user, transaction_id=w.plain, category_id=w.cat2, amount_minor=10_000
        )
    )


def _sql(build: Callable[[World], Any]) -> Callable[[AsyncSession, World], Awaitable[None]]:
    async def _run(s: AsyncSession, w: World) -> None:
        await s.execute(build(w))

    return _run


#: Every way the API, the workers or an operator can change what a forecast is computed from.
WRITES: dict[str, Callable[[AsyncSession, World], Awaitable[None]]] = {
    "insert": _insert,
    "orm-category-change": _orm_category_change,
    "bulk-update": _sql(
        lambda w: update(TransactionModel)
        .where(TransactionModel.id == w.plain)
        .values(amount_minor=77_700)
    ),
    "delete": _sql(lambda w: delete(TransactionModel).where(TransactionModel.id == w.plain)),
    "add-split": _add_split,
    "update-split": _sql(
        lambda w: update(TransactionSplitModel)
        .where(TransactionSplitModel.id == w.split)
        .values(amount_minor=5_000)
    ),
    "delete-split": _sql(
        lambda w: delete(TransactionSplitModel).where(TransactionSplitModel.id == w.split)
    ),
    "wallet-delete-cascade": _sql(lambda w: delete(WalletModel).where(WalletModel.id == w.wallet)),
    "category-delete-set-null": _sql(
        lambda w: delete(CategoryModel).where(CategoryModel.id == w.cat)
    ),
}


async def _version(sf: async_sessionmaker[AsyncSession], user_id: UUID) -> UUID | None:
    async with sf() as s:
        return await SqlAlchemyForecastSnapshotRepository(s).get_expense_version(user_id)


async def _served_hash(
    sf: async_sessionmaker[AsyncSession], cache: InMemoryForecastCache, user_id: UUID
) -> str:
    async with sf() as s:
        service = build_forecast_service(s, Settings(ml_celery_enabled=True), cache=cache)
        return await service._current_input_hash(user_id)


async def _true_hash(sf: async_sessionmaker[AsyncSession], user_id: UUID) -> str:
    async with sf() as s:
        series = await SqlAlchemyAnalyticsRepository(s).get_daily_expense_series(user_id)
    return forecast_input_hash(*series, model_version=forecast_model_version())


@pytest.mark.parametrize("write", WRITES)
async def test_every_write_renews_the_token_and_the_hash_stays_correct(
    test_app: App, write: str
) -> None:
    _, sf = test_app
    w, cache = World(), InMemoryForecastCache()
    async with sf() as s:
        await w.create(s)
    version, other_version = await _version(sf, w.user), await _version(sf, w.other)
    before = await _served_hash(sf, cache, w.user)
    assert before == await _true_hash(sf, w.user)

    async with sf() as s:
        await WRITES[write](s, w)
        await s.commit()

    assert await _version(sf, w.user) != version
    assert await _version(sf, w.other) == other_version  # the bystander keeps its token
    after = await _served_hash(sf, cache, w.user)
    assert after == await _true_hash(sf, w.user)
    assert after != before


async def test_unchanged_data_is_hashed_once(
    test_app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sf = test_app
    w, cache = World(), InMemoryForecastCache()
    async with sf() as s:
        await w.create(s)
    loads: list[UUID] = []
    real = SqlAlchemyAnalyticsRepository.get_daily_expense_series

    async def _spy(self: SqlAlchemyAnalyticsRepository, user_id: UUID, **kw: Any) -> Any:
        loads.append(user_id)
        return await real(self, user_id, **kw)

    monkeypatch.setattr(SqlAlchemyAnalyticsRepository, "get_daily_expense_series", _spy)
    first = await _served_hash(sf, cache, w.user)
    async with sf() as s:  # budgets are not a forecast input
        s.add(
            BudgetModel(user_id=w.user, category_id=w.cat, amount_minor=100, start_date=WHEN.date())
        )
        await s.commit()
    assert [await _served_hash(sf, cache, w.user) for _ in range(3)] == [first] * 3
    assert loads == [w.user]
    # Another user's entry is never shared.
    assert await _served_hash(sf, cache, w.other) != first
    assert loads == [w.user, w.other]


async def test_deleting_the_account_still_works(test_app: App) -> None:
    """The cascade fires the triggers for a user row that is already gone."""
    _, sf = test_app
    w = World()
    async with sf() as s:
        await w.create(s)
        await s.execute(delete(UserModel).where(UserModel.id == w.user))
        await s.commit()
    assert await _version(sf, w.user) is None
    assert await _version(sf, w.other) is not None
