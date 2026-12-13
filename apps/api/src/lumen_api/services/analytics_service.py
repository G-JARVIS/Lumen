from collections import defaultdict
from datetime import UTC, date, datetime, timedelta, tzinfo
from uuid import UUID

from lumen_api.domain.entities import (
    AnalyticsSummary,
    CategoryBreakdownItem,
    DailyTotalsItem,
    FlowLink,
    FlowNode,
    FlowNodeKind,
    MoneyFlows,
    MonthlyTrendItem,
    TransactionType,
)
from lumen_api.domain.errors import ValidationError
from lumen_api.domain.repositories import AnalyticsRepository, UserRepository
from lumen_api.domain.wallet_rules import assets_and_liabilities
from lumen_api.services.timezones import local_date, local_days_window_utc, resolve_timezone
from lumen_api.services.wallet_service import WalletService

#: Longest window the per-day endpoints accept (about 13 months).
MAX_DAY_RANGE = 400
#: Default window for /analytics/daily when no dates are given.
DEFAULT_DAILY_DAYS = 90


def _top_merchant(spend: dict[str, int] | None) -> str | None:
    """Largest expense total wins; ties break alphabetically so the result is stable."""
    if not spend:
        return None
    return min(spend.items(), key=lambda kv: (-kv[1], kv[0]))[0]


class AnalyticsService:
    """Application service for financial summary, category breakdown, and monthly trends."""

    def __init__(
        self,
        *,
        analytics_repo: AnalyticsRepository,
        wallet_service: WalletService,
        user_repo: UserRepository | None = None,
    ) -> None:
        self._analytics = analytics_repo
        self._wallets = wallet_service
        self._users = user_repo

    async def _user_timezone(self, user_id: UUID) -> tzinfo:
        user = await self._users.get_by_id(user_id) if self._users is not None else None
        return resolve_timezone(user.timezone if user is not None else None)

    @staticmethod
    def _validate_day_range(first_day: date, last_day: date) -> None:
        if last_day < first_day:
            raise ValidationError(
                code="ANALYTICS_INVALID_RANGE",
                message="end_date must be on or after start_date.",
            )
        if (last_day - first_day).days + 1 > MAX_DAY_RANGE:
            raise ValidationError(
                code="ANALYTICS_RANGE_TOO_LONG",
                message=f"Date range must be at most {MAX_DAY_RANGE} days.",
            )

    async def get_daily_totals(
        self,
        *,
        user_id: UUID,
        start_day: date | None = None,
        end_day: date | None = None,
    ) -> list[DailyTotalsItem]:
        """Per-day income/expense in the user's timezone; every day in range is present."""
        tz = await self._user_timezone(user_id)
        last_day = end_day or datetime.now(tz).date()
        first_day = start_day or last_day - timedelta(days=DEFAULT_DAILY_DAYS - 1)
        self._validate_day_range(first_day, last_day)

        start_utc, end_utc = local_days_window_utc(first_day, last_day, tz)
        events = await self._analytics.list_income_expense_events(
            user_id, start_utc=start_utc, end_utc=end_utc
        )
        buckets: dict[date, list[int]] = defaultdict(lambda: [0, 0, 0])
        merchant_spend: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for occurred_at, txn_type, amount_minor, merchant in events:
            local_day = local_date(occurred_at, tz)
            bucket = buckets[local_day]
            if txn_type == TransactionType.INCOME:
                bucket[0] += amount_minor
            else:
                bucket[1] += amount_minor
                if merchant is not None:
                    merchant_spend[local_day][merchant] += amount_minor
            bucket[2] += 1

        items: list[DailyTotalsItem] = []
        day = first_day
        while day <= last_day:
            income, expense, count = buckets.get(day, [0, 0, 0])
            items.append(
                DailyTotalsItem(
                    day=day,
                    income_minor=income,
                    expense_minor=expense,
                    transaction_count=count,
                    top_merchant=_top_merchant(merchant_spend.get(day)),
                )
            )
            day += timedelta(days=1)
        return items

    async def get_money_flows(
        self,
        *,
        user_id: UUID,
        start_day: date | None = None,
        end_day: date | None = None,
    ) -> MoneyFlows:
        """Income categories → wallets → expense categories for a local-day window.

        Defaults to the current month to date. Transfers are excluded. No synthetic nodes
        (e.g. "saved") are added: wallet inflow and outflow need not balance.
        """
        tz = await self._user_timezone(user_id)
        last_day = end_day or datetime.now(tz).date()
        first_day = start_day or last_day.replace(day=1)
        self._validate_day_range(first_day, last_day)

        start_utc, end_utc = local_days_window_utc(first_day, last_day, tz)
        edges = await self._analytics.get_flow_edge_totals(
            user_id, start_utc=start_utc, end_utc=end_utc
        )

        nodes: dict[str, FlowNode] = {}
        wallet_in: dict[str, int] = defaultdict(int)
        wallet_out: dict[str, int] = defaultdict(int)
        links: list[FlowLink] = []
        total_income = 0
        total_expense = 0

        def node(node_id: str, kind: FlowNodeKind, label: str, ref: UUID | None) -> str:
            if node_id not in nodes:
                nodes[node_id] = FlowNode(
                    id=node_id, kind=kind, label=label, ref_id=ref, total_minor=0
                )
            return node_id

        for e in edges:
            wallet = node(f"wallet:{e.wallet_id}", FlowNodeKind.WALLET, e.wallet_name, e.wallet_id)
            cat_key = str(e.category_id) if e.category_id else "uncategorized"
            if e.kind == FlowNodeKind.INCOME:
                src = node(f"income:{cat_key}", FlowNodeKind.INCOME, e.category_name, e.category_id)
                links.append(FlowLink(source=src, target=wallet, amount_minor=e.amount_minor))
                nodes[src].total_minor += e.amount_minor
                wallet_in[wallet] += e.amount_minor
                total_income += e.amount_minor
            else:
                dst = node(
                    f"expense:{cat_key}", FlowNodeKind.EXPENSE, e.category_name, e.category_id
                )
                links.append(FlowLink(source=wallet, target=dst, amount_minor=e.amount_minor))
                nodes[dst].total_minor += e.amount_minor
                wallet_out[wallet] += e.amount_minor
                total_expense += e.amount_minor

        for node_id, n in nodes.items():
            if n.kind == FlowNodeKind.WALLET:
                n.total_minor = max(wallet_in[node_id], wallet_out[node_id])

        order = {FlowNodeKind.INCOME: 0, FlowNodeKind.WALLET: 1, FlowNodeKind.EXPENSE: 2}
        ordered = sorted(nodes.values(), key=lambda n: (order[n.kind], -n.total_minor, n.label))
        return MoneyFlows(
            start_day=first_day,
            end_day=last_day,
            nodes=ordered,
            links=links,
            total_income_minor=total_income,
            total_expense_minor=total_expense,
        )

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
        # The wallets the user sees: an archived wallet leaves net worth along with the list.
        assets_minor, liabilities_minor = assets_and_liabilities(
            w.balance_minor for w in wallets if not w.is_archived
        )
        return AnalyticsSummary(
            total_income_minor=total_income_minor,
            total_expense_minor=total_expense_minor,
            net_savings_minor=net_savings_minor,
            savings_rate_percent=savings_rate_percent,
            net_worth_minor=assets_minor - liabilities_minor,
            assets_minor=assets_minor,
            liabilities_minor=liabilities_minor,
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
