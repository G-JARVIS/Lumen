from datetime import UTC, date, datetime
from uuid import UUID

from lumen_api.domain.entities import (
    Goal,
    GoalContribution,
    GoalStatus,
    GoalWithProgress,
)
from lumen_api.domain.errors import NotFoundError, ValidationError
from lumen_api.domain.repositories import GoalRepository, WalletRepository


def _to_goal_with_progress(
    goal: Goal, total_minor: int, contributions_count: int
) -> GoalWithProgress:
    remaining_minor = max(0, goal.target_amount_minor - total_minor)
    progress_percent = (
        round(min(100.0, (total_minor / goal.target_amount_minor) * 100.0), 2)
        if goal.target_amount_minor > 0
        else 0.0
    )
    return GoalWithProgress(
        id=goal.id,
        user_id=goal.user_id,
        name=goal.name,
        target_amount_minor=goal.target_amount_minor,
        target_date=goal.target_date,
        status=goal.status,
        current_amount_minor=total_minor,
        remaining_minor=remaining_minor,
        progress_percent=progress_percent,
        contributions_count=contributions_count,
        created_at=goal.created_at,
        updated_at=goal.updated_at,
    )


class GoalService:
    """Application service for savings goals and wallet-linked contributions."""

    def __init__(
        self,
        *,
        goal_repo: GoalRepository,
        wallet_repo: WalletRepository,
    ) -> None:
        self._goals = goal_repo
        self._wallets = wallet_repo

    async def list_goals(self, *, user_id: UUID) -> list[GoalWithProgress]:
        goals = await self._goals.list_for_user(user_id)
        totals = await self._goals.get_contribution_totals(user_id)
        return [_to_goal_with_progress(g, *totals.get(g.id, (0, 0))) for g in goals]

    async def get_goal(self, *, user_id: UUID, goal_id: UUID) -> GoalWithProgress:
        goal = await self._goals.get_for_user(user_id, goal_id)
        if goal is None:
            raise NotFoundError(code="GOAL_NOT_FOUND", message="Goal not found.")
        total_minor, count = await self._goals.get_goal_contribution_total(user_id, goal_id)
        return _to_goal_with_progress(goal, total_minor, count)

    async def create_goal(
        self,
        *,
        user_id: UUID,
        name: str,
        target_amount_minor: int,
        target_date: date | None = None,
    ) -> GoalWithProgress:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValidationError(
                code="GOAL_INVALID_NAME",
                message="Goal name cannot be empty.",
            )
        if target_amount_minor <= 0:
            raise ValidationError(
                code="GOAL_INVALID_TARGET",
                message="Goal target amount must be positive.",
            )
        goal = await self._goals.create_for_user(
            user_id=user_id,
            name=cleaned_name,
            target_amount_minor=target_amount_minor,
            target_date=target_date,
        )
        return _to_goal_with_progress(goal, 0, 0)

    async def update_goal(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        name: str | None = None,
        target_amount_minor: int | None = None,
        target_date: date | None = None,
        clear_target_date: bool = False,
        status: GoalStatus | None = None,
    ) -> GoalWithProgress:
        if target_amount_minor is not None and target_amount_minor <= 0:
            raise ValidationError(
                code="GOAL_INVALID_TARGET",
                message="Goal target amount must be positive.",
            )
        cleaned_name = name.strip() if name is not None else None
        if cleaned_name is not None and not cleaned_name:
            raise ValidationError(
                code="GOAL_INVALID_NAME",
                message="Goal name cannot be empty.",
            )
        goal = await self._goals.update_for_user(
            user_id=user_id,
            goal_id=goal_id,
            name=cleaned_name,
            target_amount_minor=target_amount_minor,
            target_date=target_date,
            clear_target_date=clear_target_date,
            status=status,
        )
        if goal is None:
            raise NotFoundError(code="GOAL_NOT_FOUND", message="Goal not found.")
        total_minor, count = await self._goals.get_goal_contribution_total(user_id, goal_id)
        return _to_goal_with_progress(goal, total_minor, count)

    async def delete_goal(self, *, user_id: UUID, goal_id: UUID) -> None:
        deleted = await self._goals.delete_for_user(user_id, goal_id)
        if not deleted:
            raise NotFoundError(code="GOAL_NOT_FOUND", message="Goal not found.")

    async def list_contributions(self, *, user_id: UUID, goal_id: UUID) -> list[GoalContribution]:
        await self.get_goal(user_id=user_id, goal_id=goal_id)
        return await self._goals.list_contributions(user_id, goal_id)

    async def add_contribution(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        wallet_id: UUID | None,
        amount_minor: int,
        contributed_at: datetime | None = None,
        note: str | None = None,
    ) -> GoalContribution:
        if amount_minor <= 0:
            raise ValidationError(
                code="GOAL_INVALID_CONTRIBUTION",
                message="Contribution amount must be positive.",
            )
        goal = await self._goals.get_for_user(user_id, goal_id)
        if goal is None:
            raise NotFoundError(code="GOAL_NOT_FOUND", message="Goal not found.")
        if goal.status == GoalStatus.CANCELLED:
            raise ValidationError(
                code="GOAL_CANCELLED",
                message="Cannot contribute to a cancelled goal.",
            )
        if wallet_id is not None:
            wallet = await self._wallets.get_for_user(user_id, wallet_id)
            if wallet is None:
                raise NotFoundError(code="WALLET_NOT_FOUND", message="Wallet not found.")

        effective_at = contributed_at or datetime.now(UTC)
        contribution = await self._goals.add_contribution(
            user_id=user_id,
            goal_id=goal_id,
            wallet_id=wallet_id,
            amount_minor=amount_minor,
            contributed_at=effective_at,
            note=note,
        )

        total_minor, _ = await self._goals.get_goal_contribution_total(user_id, goal_id)
        if total_minor >= goal.target_amount_minor and goal.status == GoalStatus.ACTIVE:
            await self._goals.update_for_user(
                user_id=user_id,
                goal_id=goal_id,
                status=GoalStatus.COMPLETED,
            )

        return contribution

    async def delete_contribution(
        self, *, user_id: UUID, goal_id: UUID, contribution_id: UUID
    ) -> None:
        await self.get_goal(user_id=user_id, goal_id=goal_id)
        deleted = await self._goals.delete_contribution(user_id, goal_id, contribution_id)
        if not deleted:
            raise NotFoundError(
                code="GOAL_CONTRIBUTION_NOT_FOUND",
                message="Goal contribution not found.",
            )
