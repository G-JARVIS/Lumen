from datetime import UTC, datetime
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import lumen_api.repositories.models  # noqa: F401
from lumen_api.core.database import Base
from lumen_api.domain.entities import TransactionType, WalletType
from lumen_api.repositories.category_repo import SqlAlchemyCategoryRepository
from lumen_api.repositories.transaction_repo import SqlAlchemyTransactionRepository
from lumen_api.repositories.user_repo import SqlAlchemyUserRepository
from lumen_api.repositories.wallet_repo import SqlAlchemyWalletRepository
from lumen_api.services.transaction_service import TransactionService
from lumen_api.services.wallet_service import WalletService


async def _create_test_session_factory() -> tuple[async_sessionmaker[AsyncSession], object]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    return async_sessionmaker(engine, expire_on_commit=False), engine


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    opening_balances=st.lists(
        st.integers(min_value=-1_000_000, max_value=10_000_000),
        min_size=2,
        max_size=4,
    ),
    transfers=st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=100),
            st.integers(min_value=0, max_value=100),
            st.integers(min_value=1, max_value=1_000_000),
        ),
        min_size=1,
        max_size=8,
    ),
)
@pytest.mark.asyncio
async def test_invariant_transfers_never_change_total_net_worth(
    opening_balances: list[int],
    transfers: list[tuple[int, int, int]],
) -> None:
    session_factory, engine = await _create_test_session_factory()
    try:
        async with session_factory() as session:
            user = await SqlAlchemyUserRepository(session).create(
                email=f"hyp-{uuid4()}@example.in",
                password_hash="hashed",
                full_name="Hypothesis",
            )
            wallet_repo = SqlAlchemyWalletRepository(session)
            tx_repo = SqlAlchemyTransactionRepository(session)
            wallet_service = WalletService(wallet_repo=wallet_repo, transaction_repo=tx_repo)

            wallets = []
            for idx, ob in enumerate(opening_balances):
                w = await wallet_service.create_wallet(
                    user_id=user.id,
                    name=f"W{idx}",
                    wallet_type=WalletType.BANK,
                    opening_balance_minor=ob,
                )
                wallets.append(w)

            initial_net_worth = sum(w.balance_minor for w in wallets)

            for raw_from, raw_to, amount in transfers:
                from_idx = raw_from % len(wallets)
                to_idx = raw_to % len(wallets)
                if from_idx == to_idx:
                    to_idx = (from_idx + 1) % len(wallets)
                await wallet_service.execute_transfer(
                    user_id=user.id,
                    from_wallet_id=wallets[from_idx].id,
                    to_wallet_id=wallets[to_idx].id,
                    amount_minor=amount,
                    occurred_at=datetime.now(UTC),
                )
                current_wallets = await wallet_service.list_wallets(user_id=user.id)
                assert sum(w.balance_minor for w in current_wallets) == initial_net_worth
    finally:
        await engine.dispose()  # type: ignore[attr-defined]


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    opening_balance=st.integers(min_value=-500_000, max_value=5_000_000),
    entries=st.lists(
        st.tuples(
            st.sampled_from([TransactionType.INCOME, TransactionType.EXPENSE]),
            st.integers(min_value=1, max_value=500_000),
        ),
        min_size=1,
        max_size=10,
    ),
    transfer_amount=st.integers(min_value=1, max_value=500_000),
)
@pytest.mark.asyncio
async def test_invariant_wallet_balance_equals_opening_plus_signed_ledger_sum(
    opening_balance: int,
    entries: list[tuple[TransactionType, int]],
    transfer_amount: int,
) -> None:
    session_factory, engine = await _create_test_session_factory()
    try:
        async with session_factory() as session:
            user = await SqlAlchemyUserRepository(session).create(
                email=f"hyp-{uuid4()}@example.in",
                password_hash="hashed",
                full_name="Hypothesis",
            )
            wallet_repo = SqlAlchemyWalletRepository(session)
            tx_repo = SqlAlchemyTransactionRepository(session)
            cat_repo = SqlAlchemyCategoryRepository(session)
            wallet_service = WalletService(wallet_repo=wallet_repo, transaction_repo=tx_repo)
            tx_service = TransactionService(
                transaction_repo=tx_repo,
                wallet_repo=wallet_repo,
                category_repo=cat_repo,
            )

            w1 = await wallet_service.create_wallet(
                user_id=user.id,
                name="Primary",
                wallet_type=WalletType.BANK,
                opening_balance_minor=opening_balance,
            )
            w2 = await wallet_service.create_wallet(
                user_id=user.id,
                name="Secondary",
                wallet_type=WalletType.CASH,
                opening_balance_minor=0,
            )

            expected_signed_sum = 0
            for txn_type, amt in entries:
                txn = await tx_service.create_transaction(
                    user_id=user.id,
                    wallet_id=w1.id,
                    amount_minor=amt,
                    txn_type=txn_type,
                    occurred_at=datetime.now(UTC),
                )
                expected_signed_sum += txn.signed_amount_minor()

            transfer = await wallet_service.execute_transfer(
                user_id=user.id,
                from_wallet_id=w1.id,
                to_wallet_id=w2.id,
                amount_minor=transfer_amount,
                occurred_at=datetime.now(UTC),
            )
            expected_signed_sum += transfer.outflow_transaction.signed_amount_minor()

            refreshed_w1 = await wallet_service.get_wallet(user_id=user.id, wallet_id=w1.id)
            assert refreshed_w1.balance_minor == opening_balance + expected_signed_sum
    finally:
        await engine.dispose()  # type: ignore[attr-defined]


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    ob1=st.integers(min_value=0, max_value=5_000_000),
    ob2=st.integers(min_value=0, max_value=5_000_000),
    amount=st.integers(min_value=1, max_value=1_000_000),
    delete_inflow_leg=st.booleans(),
)
@pytest.mark.asyncio
async def test_invariant_deleting_transfer_deletes_both_legs(
    ob1: int,
    ob2: int,
    amount: int,
    delete_inflow_leg: bool,
) -> None:
    session_factory, engine = await _create_test_session_factory()
    try:
        async with session_factory() as session:
            user = await SqlAlchemyUserRepository(session).create(
                email=f"hyp-{uuid4()}@example.in",
                password_hash="hashed",
                full_name="Hypothesis",
            )
            wallet_repo = SqlAlchemyWalletRepository(session)
            tx_repo = SqlAlchemyTransactionRepository(session)
            cat_repo = SqlAlchemyCategoryRepository(session)
            wallet_service = WalletService(wallet_repo=wallet_repo, transaction_repo=tx_repo)
            tx_service = TransactionService(
                transaction_repo=tx_repo,
                wallet_repo=wallet_repo,
                category_repo=cat_repo,
            )

            w1 = await wallet_service.create_wallet(
                user_id=user.id,
                name="W1",
                wallet_type=WalletType.BANK,
                opening_balance_minor=ob1,
            )
            w2 = await wallet_service.create_wallet(
                user_id=user.id,
                name="W2",
                wallet_type=WalletType.SAVINGS,
                opening_balance_minor=ob2,
            )

            transfer = await wallet_service.execute_transfer(
                user_id=user.id,
                from_wallet_id=w1.id,
                to_wallet_id=w2.id,
                amount_minor=amount,
                occurred_at=datetime.now(UTC),
            )

            leg_id = (
                transfer.inflow_transaction.id
                if delete_inflow_leg
                else transfer.outflow_transaction.id
            )
            await tx_service.delete_transaction(user_id=user.id, transaction_id=leg_id)

            remaining = await tx_repo.get_by_transfer_group(
                user_id=user.id, transfer_group_id=transfer.transfer_group_id
            )
            assert remaining == []

            w1_after = await wallet_service.get_wallet(user_id=user.id, wallet_id=w1.id)
            w2_after = await wallet_service.get_wallet(user_id=user.id, wallet_id=w2.id)
            assert w1_after.balance_minor == ob1
            assert w2_after.balance_minor == ob2
    finally:
        await engine.dispose()  # type: ignore[attr-defined]
