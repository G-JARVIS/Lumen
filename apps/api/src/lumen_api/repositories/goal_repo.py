from datetime import date, datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import Goal, GoalContribution, GoalStatus
from lumen_api.repositories.models import GoalContributionModel, GoalModel


def _to_goal(model: GoalModel) -> Goal:
    return Goal(
        id=model.id,
        user_id=model.user_id,
        name=model.name,
        target_amount_minor=model.target_amount_minor,
        target_date=model.target_date,
        status=GoalStatus(model.status),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_contribution(model: GoalContributionModel) -> GoalContribution:
    return GoalContribution(
        id=model.id,
        user_id=model.user_id,
        goal_id=model.goal_id,
        wallet_id=model.wallet_id,
        amount_minor=model.amount_minor,
        contributed_at=model.contributed_at,
        note=model.note,
        created_at=model.created_at,
    )


class SqlAlchemyGoalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_user(self, user_id: UUID) -> list[Goal]:
        stmt = (
            select(GoalModel)
            .where(GoalModel.user_id == user_id)
            .order_by(GoalModel.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return [_to_goal(row) for row in result.scalars().all()]

    async def get_for_user(self, user_id: UUID, goal_id: UUID) -> Goal | None:
        stmt = select(GoalModel).where(
            GoalModel.id == goal_id,
            GoalModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_goal(model) if model is not None else None

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        name: str,
        target_amount_minor: int,
        target_date: date | None,
    ) -> Goal:
        model = GoalModel(
            user_id=user_id,
            name=name,
            target_amount_minor=target_amount_minor,
            target_date=target_date,
            status=GoalStatus.ACTIVE.value,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_goal(model)

    async def update_for_user(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        name: str | None = None,
        target_amount_minor: int | None = None,
        target_date: date | None = None,
        clear_target_date: bool = False,
        status: GoalStatus | None = None,
    ) -> Goal | None:
        stmt = select(GoalModel).where(
            GoalModel.id == goal_id,
            GoalModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None

        if name is not None:
            model.name = name
        if target_amount_minor is not None:
            model.target_amount_minor = target_amount_minor
        if clear_target_date:
            model.target_date = None
        elif target_date is not None:
            model.target_date = target_date
        if status is not None:
            model.status = status.value

        await self._session.commit()
        await self._session.refresh(model)
        return _to_goal(model)

    async def delete_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        stmt = delete(GoalModel).where(
            GoalModel.id == goal_id,
            GoalModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def list_contributions(self, user_id: UUID, goal_id: UUID) -> list[GoalContribution]:
        stmt = (
            select(GoalContributionModel)
            .where(
                GoalContributionModel.user_id == user_id,
                GoalContributionModel.goal_id == goal_id,
            )
            .order_by(GoalContributionModel.contributed_at.desc())
        )
        result = await self._session.execute(stmt)
        return [_to_contribution(row) for row in result.scalars().all()]

    async def get_contribution_totals(self, user_id: UUID) -> dict[UUID, tuple[int, int]]:
        stmt = (
            select(
                GoalContributionModel.goal_id,
                func.coalesce(func.sum(GoalContributionModel.amount_minor), 0),
                func.count(GoalContributionModel.id),
            )
            .where(GoalContributionModel.user_id == user_id)
            .group_by(GoalContributionModel.goal_id)
        )
        result = await self._session.execute(stmt)
        return {row[0]: (int(row[1]), int(row[2])) for row in result.all()}

    async def get_goal_contribution_total(self, user_id: UUID, goal_id: UUID) -> tuple[int, int]:
        stmt = select(
            func.coalesce(func.sum(GoalContributionModel.amount_minor), 0),
            func.count(GoalContributionModel.id),
        ).where(
            GoalContributionModel.user_id == user_id,
            GoalContributionModel.goal_id == goal_id,
        )
        result = await self._session.execute(stmt)
        row = result.one()
        return int(row[0]), int(row[1])

    async def add_contribution(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        wallet_id: UUID | None,
        amount_minor: int,
        contributed_at: datetime,
        note: str | None,
    ) -> GoalContribution:
        model = GoalContributionModel(
            user_id=user_id,
            goal_id=goal_id,
            wallet_id=wallet_id,
            amount_minor=amount_minor,
            contributed_at=contributed_at,
            note=note,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_contribution(model)

    async def delete_contribution(
        self, user_id: UUID, goal_id: UUID, contribution_id: UUID
    ) -> bool:
        stmt = delete(GoalContributionModel).where(
            GoalContributionModel.id == contribution_id,
            GoalContributionModel.goal_id == goal_id,
            GoalContributionModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        await self._session.commit()
        return bool(result.rowcount)  # type: ignore[attr-defined]
