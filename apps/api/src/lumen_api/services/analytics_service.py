from datetime import UTC, datetime
from uuid import UUID

from lumen_api.domain.entities import (
    AnalyticsSummary,
    CategoryBreakdownItem,
    MonthlyTrendItem,
    TransactionType,
)
from lumen_api.domain.errors import ValidationError
from lumen_api.domain.repositories import AnalyticsRepository
from lumen_api.services.wallet_service import WalletService


class AnalyticsService:
    """Application service for financial summary, category breakdown, and monthly trends."""

    def __init__(
        self,
        *,
        analytics_repo: AnalyticsRepository,
        wallet_service: WalletService,
    ) -> None:
        self._analytics = analytics_repo
        self._wallets = wallet_service

    async def get_summary(
        self,
        *,
        user_id: UUID,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> AnalyticsSummary:
        total_income_minor, total_expense_minor = await self._analytics.get_income_expense_totals(
            user_id, start_date=start_date, end_date=end_date
        )
        net_savings_minor = total_income_minor - total_expense_minor
        savings_rate_percent = (
            round((net_savings_minor / total_income_minor) * 100.0, 2)
            if total_income_minor > 0
            else 0.0
        )
        wallets = await self._wallets.list_wallets(user_id=user_id)
        net_worth_minor = sum(w.balance_minor for w in wallets)
        return AnalyticsSummary(
            total_income_minor=total_income_minor,
            total_expense_minor=total_expense_minor,
            net_savings_minor=net_savings_minor,
            savings_rate_percent=savings_rate_percent,
            net_worth_minor=net_worth_minor,
        )

    async def get_category_breakdown(
        self,
        *,
        user_id: UUID,
        txn_type: TransactionType = TransactionType.EXPENSE,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> list[CategoryBreakdownItem]:
        if txn_type == TransactionType.TRANSFER:
            raise ValidationError(
                code="ANALYTICS_INVALID_TYPE",
                message="Category breakdown is only supported for income or expense.",
            )
        return await self._analytics.get_category_breakdown(
            user_id,
            txn_type=txn_type,
            start_date=start_date,
            end_date=end_date,
        )

    async def get_monthly_trend(
        self,
        *,
        user_id: UUID,
        months: int = 6,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> list[MonthlyTrendItem]:
        if months < 1 or months > 36:
            raise ValidationError(
                code="ANALYTICS_INVALID_MONTHS",
                message="Months must be between 1 and 36.",
            )
        now = datetime.now(UTC)
        effective_end = end_date or now
        if start_date is not None:
            effective_start = start_date
        else:
            # Go back (months - 1) months from effective_end's month
            total_months = effective_end.year * 12 + (effective_end.month - 1) - (months - 1)
            start_year, start_month_zero = divmod(total_months, 12)
            effective_start = datetime(start_year, start_month_zero + 1, 1, tzinfo=UTC)

        return await self._analytics.get_monthly_trend(
            user_id,
            start_date=effective_start,
            end_date=effective_end,
        )
