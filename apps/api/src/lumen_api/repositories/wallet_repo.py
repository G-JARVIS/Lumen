from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import Wallet, WalletType
from lumen_api.repositories.models import TransactionModel, WalletModel


def _to_wallet(model: WalletModel) -> Wallet:
    return Wallet(
        id=model.id,
        user_id=model.user_id,
        name=model.name,
        type=WalletType(model.type),
        currency=model.currency,
        opening_balance_minor=model.opening_balance_minor,
        credit_limit_minor=model.credit_limit_minor,
        is_archived=model.is_archived,
        allow_overdraft=model.allow_overdraft,
        account_last4=model.account_last4,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _signed_amount_expr() -> ColumnElement[int]:
    return case(
        (TransactionModel.type == "income", TransactionModel.amount_minor),
        (TransactionModel.type == "expense", -TransactionModel.amount_minor),
        (
            and_(
                TransactionModel.type == "transfer",
                TransactionModel.direction == "inflow",
            ),
            TransactionModel.amount_minor,
        ),
        else_=-TransactionModel.amount_minor,
    )


class SqlAlchemyWalletRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_user(self, user_id: UUID) -> list[Wallet]:
        stmt = (
            select(WalletModel)
            .where(WalletModel.user_id == user_id)
            .order_by(WalletModel.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return [_to_wallet(row) for row in result.scalars().all()]

    async def get_for_user(self, user_id: UUID, wallet_id: UUID) -> Wallet | None:
        stmt = select(WalletModel).where(
            WalletModel.id == wallet_id,
            WalletModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_wallet(model) if model is not None else None

    async def lock_for_user(
        self, user_id: UUID, wallet_ids: Collection[UUID]
    ) -> dict[UUID, Wallet]:
        stmt = (
            select(WalletModel)
            .where(WalletModel.user_id == user_id, WalletModel.id.in_(wallet_ids))
            # One fixed order for everyone: transfers A to B and B to A cannot wait for each other.
            .order_by(WalletModel.id)
            .with_for_update()
            # The session may hold a copy read before another request's commit.
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        return {model.id: _to_wallet(model) for model in result.scalars().all()}

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        name: str,
        wallet_type: WalletType,
        currency: str,
        opening_balance_minor: int,
        credit_limit_minor: int | None,
        allow_overdraft: bool = True,
        account_last4: str | None = None,
    ) -> Wallet:
        model = WalletModel(
            user_id=user_id,
            name=name,
            type=wallet_type.value,
            currency=currency,
            opening_balance_minor=opening_balance_minor,
            credit_limit_minor=credit_limit_minor,
            allow_overdraft=allow_overdraft,
            account_last4=account_last4,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_wallet(model)

    async def update_for_user(
        self,
        *,
        user_id: UUID,
        wallet_id: UUID,
        name: str | None = None,
        credit_limit_minor: int | None = None,
        clear_credit_limit: bool = False,
        is_archived: bool | None = None,
        allow_overdraft: bool | None = None,
        account_last4: str | None = None,
    ) -> Wallet | None:
        """Update the given fields; an empty ``account_last4`` clears it."""
        stmt = select(WalletModel).where(
            WalletModel.id == wallet_id,
            WalletModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None

        if name is not None:
            model.name = name
        if clear_credit_limit:
            model.credit_limit_minor = None
        elif credit_limit_minor is not None:
            model.credit_limit_minor = credit_limit_minor
        if is_archived is not None:
            model.is_archived = is_archived
        if allow_overdraft is not None:
            model.allow_overdraft = allow_overdraft
        if account_last4 is not None:
            model.account_last4 = account_last4 or None

        await self._session.commit()
        await self._session.refresh(model)
        return _to_wallet(model)

    async def delete_for_user(self, user_id: UUID, wallet_id: UUID) -> bool:
        stmt = delete(WalletModel).where(
            WalletModel.id == wallet_id,
            WalletModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def get_signed_ledger_sums(self, user_id: UUID) -> dict[UUID, int]:
        stmt = (
            select(
                TransactionModel.wallet_id,
                func.coalesce(func.sum(_signed_amount_expr()), 0),
            )
            .where(TransactionModel.user_id == user_id)
            .group_by(TransactionModel.wallet_id)
        )
        result = await self._session.execute(stmt)
        return {row[0]: int(row[1]) for row in result.all()}

    async def get_signed_ledger_sum(self, user_id: UUID, wallet_id: UUID) -> int:
        stmt = select(func.coalesce(func.sum(_signed_amount_expr()), 0)).where(
            TransactionModel.user_id == user_id,
            TransactionModel.wallet_id == wallet_id,
        )
        result = await self._session.execute(stmt)
        return int(result.scalar_one())

    async def get_flows(
        self, user_id: UUID, *, start_utc: datetime, end_utc: datetime
    ) -> dict[UUID, tuple[int, int]]:
        """(money in, money out) per wallet in [start, end), transfers included."""
        signed = _signed_amount_expr()
        stmt = (
            select(
                TransactionModel.wallet_id,
                func.coalesce(func.sum(case((signed > 0, signed), else_=0)), 0),
                func.coalesce(func.sum(case((signed < 0, -signed), else_=0)), 0),
            )
            .where(
                TransactionModel.user_id == user_id,
                TransactionModel.occurred_at >= start_utc,
                TransactionModel.occurred_at < end_utc,
            )
            .group_by(TransactionModel.wallet_id)
        )
        rows = (await self._session.execute(stmt)).all()
        return {row[0]: (int(row[1]), int(row[2])) for row in rows}

    async def list_signed_entries(
        self, user_id: UUID, *, start_utc: datetime, wallet_id: UUID | None = None
    ) -> list[tuple[UUID, datetime, int]]:
        """(wallet, time, signed amount) of every ledger row from ``start_utc`` on."""
        stmt = select(
            TransactionModel.wallet_id, TransactionModel.occurred_at, _signed_amount_expr()
        ).where(TransactionModel.user_id == user_id, TransactionModel.occurred_at >= start_utc)
        if wallet_id is not None:
            stmt = stmt.where(TransactionModel.wallet_id == wallet_id)
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1], int(row[2])) for row in rows]
