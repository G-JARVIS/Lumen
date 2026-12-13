"""Simultaneous requests against the same wallets (ADR-0018).

SQLite ignores row locks, so these tests need PostgreSQL:
    TEST_DATABASE_URL=postgresql+asyncpg://user:password@host:5432/lumen_test pytest -m postgres -s
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Awaitable
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.domain.entities import (
    IngestedTransactionInput,
    TransactionSource,
    TransactionType,
    TransferDirection,
)
from lumen_api.repositories.models import ImportBatchModel
from lumen_api.repositories.transaction_repo import SqlAlchemyTransactionRepository
from lumen_api.repositories.wallet_repo import SqlAlchemyWalletRepository

TestApp = tuple[FastAPI, async_sessionmaker[AsyncSession]]
ROUNDS = 20
IMPORT_ROUNDS = 5
#: PostgreSQL reports a deadlock after 1 s, so a hang beyond this is not one it will resolve.
TIMEOUT_SECONDS = 30


class Account:
    def __init__(self, client: AsyncClient, token: str, user_id: UUID) -> None:
        self._client = client
        self._headers = {"Authorization": f"Bearer {token}"}
        self.user_id = user_id

    async def wallet(self, balance_minor: int, *, allow_overdraft: bool = False) -> str:
        res = await self._client.post(
            "/api/v1/wallets",
            headers=self._headers,
            json={
                "name": "Wallet",
                "type": "bank",
                "opening_balance_minor": balance_minor,
                "allow_overdraft": allow_overdraft,
            },
        )
        assert res.status_code == 201, res.text
        return str(res.json()["id"])

    async def balance(self, wallet_id: str) -> int:
        res = await self._client.get(f"/api/v1/wallets/{wallet_id}", headers=self._headers)
        return int(res.json()["balance_minor"])

    async def spend(self, wallet_id: str, amount_minor: int) -> Response:
        return await self._client.post(
            "/api/v1/transactions",
            headers=self._headers,
            json={"wallet_id": wallet_id, "amount_minor": amount_minor, "type": "expense"},
        )

    async def edit(self, transaction_id: str, amount_minor: int) -> Response:
        return await self._client.patch(
            f"/api/v1/transactions/{transaction_id}",
            headers=self._headers,
            json={"amount_minor": amount_minor},
        )

    async def transfer(self, source: str, target: str, amount_minor: int) -> Response:
        return await self._client.post(
            f"/api/v1/wallets/{source}/transfer",
            headers=self._headers,
            json={"to_wallet_id": target, "amount_minor": amount_minor},
        )


async def _account(client: AsyncClient, email: str = "a@example.in") -> Account:
    res = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": "StrongPass123!"}
    )
    body = res.json()
    return Account(client, body["access_token"], UUID(body["user"]["id"]))


async def _at_once(*requests: Awaitable[Response]) -> list[int]:
    async with asyncio.timeout(TIMEOUT_SECONDS):
        return sorted(r.status_code for r in await asyncio.gather(*requests))


@pytest.mark.postgres
async def test_two_spends_at_once_cannot_both_use_the_same_money(client: AsyncClient) -> None:
    account = await _account(client)
    outcomes: Counter[tuple[tuple[int, ...], int]] = Counter()
    for _ in range(ROUNDS):
        wallet = await account.wallet(1_000)  # enough for one spend of 800, not for two
        codes = await _at_once(account.spend(wallet, 800), account.spend(wallet, 800))
        outcomes[(tuple(codes), await account.balance(wallet))] += 1
    print(f"\ntwo spends of 800 from 1000, {ROUNDS} rounds: {dict(outcomes)}")
    assert outcomes == {((201, 422), 200): ROUNDS}


@pytest.mark.postgres
async def test_a_spend_and_a_transfer_at_once_cannot_overdraw(client: AsyncClient) -> None:
    account = await _account(client)
    target = await account.wallet(0)
    outcomes: Counter[tuple[tuple[int, ...], int]] = Counter()
    for _ in range(ROUNDS):
        wallet = await account.wallet(1_000)
        codes = await _at_once(account.spend(wallet, 800), account.transfer(wallet, target, 800))
        outcomes[(tuple(codes), await account.balance(wallet))] += 1
    print(f"\na spend and a transfer of 800 from 1000, {ROUNDS} rounds: {dict(outcomes)}")
    assert outcomes == {((201, 422), 200): ROUNDS}


@pytest.mark.postgres
async def test_an_edit_and_a_spend_at_once_cannot_overdraw(client: AsyncClient) -> None:
    account = await _account(client)
    outcomes: Counter[tuple[tuple[int, ...], int]] = Counter()
    for _ in range(ROUNDS):
        wallet = await account.wallet(1_000)
        existing = (await account.spend(wallet, 100)).json()["id"]
        codes = await _at_once(account.edit(existing, 900), account.spend(wallet, 800))
        outcomes[(tuple(codes), await account.balance(wallet))] += 1
    print(f"\nan edit from 100 to 900 and a spend of 800, {ROUNDS} rounds: {dict(outcomes)}")
    assert set(outcomes) <= {((200, 422), 100), ((201, 422), 100)}


@pytest.mark.postgres
async def test_two_edits_of_one_transaction_at_once(client: AsyncClient) -> None:
    """The second edit was checked against an amount that no longer holds: it must not be applied
    on top, and the wallet ends at the amount of the edit that won."""
    account = await _account(client)
    for _ in range(ROUNDS):
        wallet = await account.wallet(1_000)
        existing = (await account.spend(wallet, 100)).json()["id"]
        codes = await _at_once(account.edit(existing, 700), account.edit(existing, 900))
        # One after the other is fine too (the second then read the first one's amount).
        assert codes in ([200, 409], [200, 200])
        assert await account.balance(wallet) in (300, 100)


@pytest.mark.postgres
async def test_opposite_transfers_at_once_do_not_deadlock(client: AsyncClient) -> None:
    account = await _account(client)
    a, b = await account.wallet(100_000), await account.wallet(100_000)
    codes: Counter[int] = Counter()
    started = asyncio.get_running_loop().time()
    for _ in range(ROUNDS):
        codes.update(
            await _at_once(
                account.transfer(a, b, 100),
                account.transfer(b, a, 100),
                account.transfer(a, b, 100),
                account.transfer(b, a, 100),
            )
        )
    seconds = asyncio.get_running_loop().time() - started
    print(f"\n{ROUNDS * 4} opposite transfers, 4 at a time: {dict(codes)} in {seconds:.1f}s")
    assert codes == {201: ROUNDS * 4}
    assert (await account.balance(a), await account.balance(b)) == (100_000, 100_000)


@pytest.mark.postgres
async def test_imported_transfers_and_manual_transfers_do_not_deadlock(
    client: AsyncClient, test_app: TestApp
) -> None:
    account = await _account(client)
    ids = sorted([await account.wallet(100_000), await account.wallet(100_000)])
    low, high = UUID(ids[0]), UUID(ids[1])
    async with test_app[1]() as session:
        batch = ImportBatchModel(
            user_id=account.user_id, filename="x", source="simulator", status="processing"
        )
        session.add(batch)
        await session.commit()
        batch_id = batch.id

    def leg(wallet: UUID, direction: TransferDirection, group: UUID) -> IngestedTransactionInput:
        return IngestedTransactionInput(
            wallet_id=wallet,
            amount_minor=100,
            txn_type=TransactionType.TRANSFER,
            category_id=None,
            merchant_raw=None,
            merchant_norm=None,
            description=None,
            occurred_at=datetime.now(UTC),
            source=TransactionSource.SIMULATOR,
            import_batch_id=batch_id,
            row_hash=uuid4().hex,
            direction=direction,
            transfer_group_id=group,
        )

    async def import_pairs() -> None:
        """Every row of the wallet that is locked last comes first, and there are enough rows for
        more than one INSERT statement: the two wallets are reached some time apart."""
        groups = [uuid4() for _ in range(1_000)]
        rows = [leg(high, TransferDirection.OUTFLOW, g) for g in groups]
        rows += [leg(low, TransferDirection.INFLOW, g) for g in groups]
        async with test_app[1]() as session:
            await SqlAlchemyTransactionRepository(session).create_many_for_user(
                user_id=account.user_id, items=rows
            )

    codes: Counter[int] = Counter()
    async with asyncio.timeout(TIMEOUT_SECONDS):
        for _ in range(IMPORT_ROUNDS):
            _, *responses = await asyncio.gather(
                import_pairs(),
                *(account.transfer(str(low), str(high), 100) for _ in range(5)),
            )
            codes.update(r.status_code for r in responses)
    print(f"\n{IMPORT_ROUNDS} imports of 2000 rows against 5 transfers each: {dict(codes)}")
    assert codes == {201: IMPORT_ROUNDS * 5}


async def test_lock_leaves_out_wallets_of_other_users(
    client: AsyncClient, test_app: TestApp
) -> None:
    mine, theirs = await _account(client), await _account(client, "b@example.in")
    own, foreign = UUID(await mine.wallet(0)), UUID(await theirs.wallet(0))
    async with test_app[1]() as session:
        locked = await SqlAlchemyWalletRepository(session).lock_for_user(
            mine.user_id, [own, foreign]
        )
    assert set(locked) == {own}
