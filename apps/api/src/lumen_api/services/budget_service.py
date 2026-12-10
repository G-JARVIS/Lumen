from datetime import UTC, date, datetime
from uuid import UUID

from lumen_api.domain.entities import Budget, BudgetPeriod, BudgetStatus
from lumen_api.domain.errors import ConflictError, NotFoundError, ValidationError
from lumen_api.domain.events import (
    BudgetChanged,
    EventBus,
    TransactionCreated,
    TransactionDeleted,
    TransactionUpdated,
)
from lumen_api.domain.repositories import (
    AnalyticsRepository,
    BudgetRepository,
    CategoryRepository,
    NotificationRepository,
)


def parse_month(month: str) -> date:
    """Parse 'YYYY-MM' into the first day of that month."""
    try:
        parts = month.strip().split("-")
        if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2:
            raise ValueError("Invalid month format")
        year = int(parts[0])
        mon = int(parts[1])
        return date(year, mon, 1)
    except Exception as exc:
        raise ValidationError(
            code="BUDGET_INVALID_MONTH",
            message="Month must be in YYYY-MM format.",
        ) from exc


def month_bounds(month_start: date) -> tuple[datetime, datetime]:
    """Return [start, next_month_start) in UTC."""
    start = datetime(month_start.year, month_start.month, 1, tzinfo=UTC)
    if month_start.month == 12:
        end = datetime(month_start.year + 1, 1, 1, tzinfo=UTC)
    else:
        end = datetime(month_start.year, month_start.month + 1, 1, tzinfo=UTC)
    return start, end


def prev_month(month_start: date) -> date:
    if month_start.month == 1:
        return date(month_start.year - 1, 12, 1)
    return date(month_start.year, month_start.month - 1, 1)


def compute_alert_level(spent_minor: int, effective_amount_minor: int) -> str:
    if effective_amount_minor <= 0:
        return "none"
    if spent_minor >= effective_amount_minor:
        return "exceeded_100"
    if spent_minor * 100 >= effective_amount_minor * 80:
        return "warning_80"
    return "none"


class BudgetService:
    """Application service for monthly category budgets, rollover, and threshold alerts."""

    def __init__(
        self,
        *,
        budget_repo: BudgetRepository,
        category_repo: CategoryRepository,
        analytics_repo: AnalyticsRepository,
        notification_repo: NotificationRepository | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        self._budgets = budget_repo
        self._categories = category_repo
        self._analytics = analytics_repo
        self._notifications = notification_repo
        self._event_bus = event_bus

    async def _publish_changed(self, user_id: UUID, budget_id: UUID) -> None:
        if self._event_bus is not None:
            await self._event_bus.publish(BudgetChanged(user_id=user_id, budget_id=budget_id))

    async def _compute_rollover(
        self,
        *,
        user_id: UUID,
        budget: Budget,
        depth: int = 0,
    ) -> int:
        if not budget.rollover_enabled or depth >= 12:
            return 0
        prev_start = prev_month(budget.start_date)
        prev_budget = await self._budgets.get_for_user_category_month(
            user_id, budget.category_id, prev_start
        )
        if prev_budget is None:
            return 0
        prev_rollover = await self._compute_rollover(
            user_id=user_id, budget=prev_budget, depth=depth + 1
        )
        prev_effective = prev_budget.amount_minor + prev_rollover
        start_dt, end_dt = month_bounds(prev_start)
        prev_spent = await self._analytics.get_category_spent_for_range(
            user_id,
            category_id=budget.category_id,
            start_date=start_dt,
            end_date=end_dt,
        )
        return max(0, prev_effective - prev_spent)

    async def _to_status(
        self,
        *,
        user_id: UUID,
        budget: Budget,
        category_name: str | None,
    ) -> BudgetStatus:
        rollover_minor = await self._compute_rollover(user_id=user_id, budget=budget)
        effective_amount_minor = budget.amount_minor + rollover_minor
        start_dt, end_dt = month_bounds(budget.start_date)
        spent_minor = await self._analytics.get_category_spent_for_range(
            user_id,
            category_id=budget.category_id,
            start_date=start_dt,
            end_date=end_dt,
        )
        remaining_minor = effective_amount_minor - spent_minor
        percentage_used = (
            round((spent_minor / effective_amount_minor) * 100.0, 2)
            if effective_amount_minor > 0
            else 0.0
        )
        alert_level = compute_alert_level(spent_minor, effective_amount_minor)
        return BudgetStatus(
            id=budget.id,
            user_id=budget.user_id,
            category_id=budget.category_id,
            category_name=category_name,
            month=budget.start_date.strftime("%Y-%m"),
            amount_minor=budget.amount_minor,
            rollover_enabled=budget.rollover_enabled,
            rollover_minor=rollover_minor,
            effective_amount_minor=effective_amount_minor,
            spent_minor=spent_minor,
            remaining_minor=remaining_minor,
            percentage_used=percentage_used,
            alert_level=alert_level,
            period=budget.period,
            start_date=budget.start_date,
            end_date=budget.end_date,
            created_at=budget.created_at,
            updated_at=budget.updated_at,
        )

    async def list_budgets(self, *, user_id: UUID, month: str | None = None) -> list[BudgetStatus]:
        start_date = parse_month(month) if month is not None else None
        budgets = await self._budgets.list_for_user(user_id, start_date=start_date)
        cats = await self._categories.list_for_user(user_id)
        cat_names = {c.id: c.name for c in cats}
        return [
            await self._to_status(
                user_id=user_id,
                budget=b,
                category_name=cat_names.get(b.category_id),
            )
            for b in budgets
        ]

    async def get_budget(self, *, user_id: UUID, budget_id: UUID) -> BudgetStatus:
        budget = await self._budgets.get_for_user(user_id, budget_id)
        if budget is None:
            raise NotFoundError(code="BUDGET_NOT_FOUND", message="Budget not found.")
        await self._publish_changed(user_id, budget.id)
        cat = await self._categories.get_accessible(user_id, budget.category_id)
        return await self._to_status(
            user_id=user_id,
            budget=budget,
            category_name=cat.name if cat else None,
        )

    async def create_budget(
        self,
        *,
        user_id: UUID,
        category_id: UUID,
        month: str,
        amount_minor: int,
        rollover_enabled: bool = False,
    ) -> BudgetStatus:
        if amount_minor <= 0:
            raise ValidationError(
                code="BUDGET_INVALID_AMOUNT",
                message="Budget amount must be positive.",
            )
        cat = await self._categories.get_accessible(user_id, category_id)
        if cat is None:
            raise NotFoundError(code="CATEGORY_NOT_FOUND", message="Category not found.")

        start_date = parse_month(month)
        existing = await self._budgets.get_for_user_category_month(user_id, category_id, start_date)
        if existing is not None:
            raise ConflictError(
                code="BUDGET_ALREADY_EXISTS",
                message="A budget already exists for this category and month.",
            )

        budget = await self._budgets.create_for_user(
            user_id=user_id,
            category_id=category_id,
            amount_minor=amount_minor,
            period=BudgetPeriod.MONTHLY,
            start_date=start_date,
            end_date=None,
            rollover_enabled=rollover_enabled,
        )
        await self._publish_changed(user_id, budget.id)
        return await self._to_status(user_id=user_id, budget=budget, category_name=cat.name)

    async def update_budget(
        self,
        *,
        user_id: UUID,
        budget_id: UUID,
        amount_minor: int | None = None,
        rollover_enabled: bool | None = None,
    ) -> BudgetStatus:
        if amount_minor is not None and amount_minor <= 0:
            raise ValidationError(
                code="BUDGET_INVALID_AMOUNT",
                message="Budget amount must be positive.",
            )
        budget = await self._budgets.update_for_user(
            user_id=user_id,
            budget_id=budget_id,
            amount_minor=amount_minor,
            rollover_enabled=rollover_enabled,
        )
        if budget is None:
            raise NotFoundError(code="BUDGET_NOT_FOUND", message="Budget not found.")
        await self._publish_changed(user_id, budget.id)
        cat = await self._categories.get_accessible(user_id, budget.category_id)
        return await self._to_status(
            user_id=user_id,
            budget=budget,
            category_name=cat.name if cat else None,
        )

    async def delete_budget(self, *, user_id: UUID, budget_id: UUID) -> None:
        deleted = await self._budgets.delete_for_user(user_id, budget_id)
        if not deleted:
            raise NotFoundError(code="BUDGET_NOT_FOUND", message="Budget not found.")
        await self._publish_changed(user_id, budget_id)

    async def evaluate_for_categories(
        self,
        *,
        user_id: UUID,
        category_ids: set[UUID],
        occurred_at: datetime,
    ) -> None:
        if self._notifications is None or not category_ids:
            return
        month_start = date(occurred_at.year, occurred_at.month, 1)
        for cat_id in category_ids:
            budget = await self._budgets.get_for_user_category_month(user_id, cat_id, month_start)
            if budget is None:
                continue
            cat = await self._categories.get_accessible(user_id, cat_id)
            cat_name = cat.name if cat else "Category"
            status = await self._to_status(user_id=user_id, budget=budget, category_name=cat_name)
            if status.alert_level == "exceeded_100":
                ref_key = f"budget:{status.id}:{status.month}:100"
                if not await self._notifications.exists_by_reference_key(user_id, ref_key):
                    await self._notifications.create_for_user(
                        user_id=user_id,
                        notification_type="budget_threshold_100",
                        title=f"Budget exceeded for {cat_name}",
                        body=(
                            f"You have spent {status.spent_minor} paise of your "
                            f"{status.effective_amount_minor} paise budget for {status.month}."
                        ),
                        reference_key=ref_key,
                    )
            elif status.alert_level == "warning_80":
                ref_key = f"budget:{status.id}:{status.month}:80"
                if not await self._notifications.exists_by_reference_key(user_id, ref_key):
                    await self._notifications.create_for_user(
                        user_id=user_id,
                        notification_type="budget_threshold_80",
                        title=f"Budget 80% reached for {cat_name}",
                        body=(
                            f"You have used {status.percentage_used}% of your "
                            f"{cat_name} budget for {status.month}."
                        ),
                        reference_key=ref_key,
                    )

    async def handle_transaction_event(
        self, event: TransactionCreated | TransactionUpdated | TransactionDeleted
    ) -> None:
        cat_ids: set[UUID] = set()
        if event.category_id is not None:
            cat_ids.add(event.category_id)
        cat_ids.update(event.split_category_ids)
        await self.evaluate_for_categories(
            user_id=event.user_id,
            category_ids=cat_ids,
            occurred_at=event.occurred_at,
        )
        if isinstance(event, TransactionUpdated) and event.previous_occurred_at is not None:
            prev_cats: set[UUID] = set()
            if event.previous_category_id is not None:
                prev_cats.add(event.previous_category_id)
            prev_cats.update(event.previous_split_category_ids)
            if prev_cats:
                await self.evaluate_for_categories(
                    user_id=event.user_id,
                    category_ids=prev_cats,
                    occurred_at=event.previous_occurred_at,
                )
