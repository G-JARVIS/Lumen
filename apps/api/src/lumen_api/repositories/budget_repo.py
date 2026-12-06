from datetime import date
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import Budget, BudgetPeriod
from lumen_api.repositories.models import BudgetModel


def _to_budget(model: BudgetModel) -> Budget:
    return Budget(
        id=model.id,
        user_id=model.user_id,
        category_id=model.category_id,
        amount_minor=model.amount_minor,
        period=BudgetPeriod(model.period),
        start_date=model.start_date,
        end_date=model.end_date,
        rollover_enabled=model.rollover_enabled,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class SqlAlchemyBudgetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_user(self, user_id: UUID, *, start_date: date | None = None) -> list[Budget]:
        stmt = select(BudgetModel).where(BudgetModel.user_id == user_id)
        if start_date is not None:
            stmt = stmt.where(BudgetModel.start_date == start_date)
        stmt = stmt.order_by(BudgetModel.start_date.desc(), BudgetModel.created_at.asc())
        result = await self._session.execute(stmt)
        return [_to_budget(row) for row in result.scalars().all()]

    async def get_for_user(self, user_id: UUID, budget_id: UUID) -> Budget | None:
        stmt = select(BudgetModel).where(
            BudgetModel.id == budget_id,
            BudgetModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_budget(model) if model is not None else None

    async def get_for_user_category_month(
        self, user_id: UUID, category_id: UUID, start_date: date
    ) -> Budget | None:
        stmt = select(BudgetModel).where(
            BudgetModel.user_id == user_id,
            BudgetModel.category_id == category_id,
            BudgetModel.period == BudgetPeriod.MONTHLY.value,
            BudgetModel.start_date == start_date,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_budget(model) if model is not None else None

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        category_id: UUID,
        amount_minor: int,
        period: BudgetPeriod,
        start_date: date,
        end_date: date | None,
        rollover_enabled: bool,
    ) -> Budget:
        model = BudgetModel(
            user_id=user_id,
            category_id=category_id,
            amount_minor=amount_minor,
            period=period.value,
            start_date=start_date,
            end_date=end_date,
            rollover_enabled=rollover_enabled,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_budget(model)

    async def update_for_user(
        self,
        *,
        user_id: UUID,
        budget_id: UUID,
        amount_minor: int | None = None,
        rollover_enabled: bool | None = None,
    ) -> Budget | None:
        stmt = select(BudgetModel).where(
            BudgetModel.id == budget_id,
            BudgetModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None

        if amount_minor is not None:
            model.amount_minor = amount_minor
        if rollover_enabled is not None:
            model.rollover_enabled = rollover_enabled

        await self._session.commit()
        await self._session.refresh(model)
        return _to_budget(model)

    async def delete_for_user(self, user_id: UUID, budget_id: UUID) -> bool:
        stmt = delete(BudgetModel).where(
            BudgetModel.id == budget_id,
            BudgetModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return bool(result.rowcount)  # type: ignore[attr-defined]
