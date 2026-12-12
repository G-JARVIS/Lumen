from collections import defaultdict
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import (
    CategoryBreakdownItem,
    FlowEdgeTotal,
    FlowNodeKind,
    MonthlyTrendItem,
    TransactionType,
)
from lumen_api.repositories.models import (
    CategoryModel,
    TransactionModel,
    TransactionSplitModel,
    WalletModel,
)


class SqlAlchemyAnalyticsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_income_expense_totals(
        self,
        user_id: UUID,
        *,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> tuple[int, int]:
        income_expr = case(
            (TransactionModel.type == TransactionType.INCOME.value, TransactionModel.amount_minor),
            else_=0,
        )
        expense_expr = case(
            (TransactionModel.type == TransactionType.EXPENSE.value, TransactionModel.amount_minor),
            else_=0,
        )
        stmt = select(
            func.coalesce(func.sum(income_expr), 0),
            func.coalesce(func.sum(expense_expr), 0),
        ).where(TransactionModel.user_id == user_id)

        if start_date is not None:
            stmt = stmt.where(TransactionModel.occurred_at >= start_date)
        if end_date is not None:
            stmt = stmt.where(TransactionModel.occurred_at <= end_date)

        result = await self._session.execute(stmt)
        row = result.one()
        return int(row[0]), int(row[1])

    async def get_category_breakdown(
        self,
        user_id: UUID,
        *,
        txn_type: TransactionType,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> list[CategoryBreakdownItem]:
        stmt = select(TransactionModel).where(
            TransactionModel.user_id == user_id,
            TransactionModel.type == txn_type.value,
        )
        if start_date is not None:
            stmt = stmt.where(TransactionModel.occurred_at >= start_date)
        if end_date is not None:
            stmt = stmt.where(TransactionModel.occurred_at <= end_date)

        txns = list((await self._session.execute(stmt)).scalars().all())
        if not txns:
            return []

        txn_ids = [t.id for t in txns]
        splits_stmt = select(TransactionSplitModel).where(
            TransactionSplitModel.transaction_id.in_(txn_ids),
            TransactionSplitModel.user_id == user_id,
        )
        splits_by_txn: dict[UUID, list[TransactionSplitModel]] = defaultdict(list)
        for split in (await self._session.execute(splits_stmt)).scalars().all():
            splits_by_txn[split.transaction_id].append(split)

        totals_by_cat: dict[UUID | None, int] = defaultdict(int)
        for txn in txns:
            txn_splits = splits_by_txn.get(txn.id)
            if txn_splits:
                for s in txn_splits:
                    totals_by_cat[s.category_id] += int(s.amount_minor)
            else:
                totals_by_cat[txn.category_id] += int(txn.amount_minor)

        cat_ids = [cid for cid in totals_by_cat if cid is not None]
        cat_names: dict[UUID, str] = {}
        if cat_ids:
            cats_stmt = select(CategoryModel).where(
                CategoryModel.id.in_(cat_ids),
                or_(CategoryModel.is_system.is_(True), CategoryModel.user_id == user_id),
            )
            for cat in (await self._session.execute(cats_stmt)).scalars().all():
                cat_names[cat.id] = cat.name

        grand_total = sum(totals_by_cat.values())
        items: list[CategoryBreakdownItem] = []
        for cid, total in totals_by_cat.items():
            pct = round((total / grand_total) * 100.0, 2) if grand_total > 0 else 0.0
            items.append(
                CategoryBreakdownItem(
                    category_id=cid,
                    category_name=cat_names.get(cid, "Uncategorized") if cid else "Uncategorized",
                    total_amount_minor=total,
                    percentage=pct,
                )
            )
        items.sort(key=lambda x: x.total_amount_minor, reverse=True)
        return items

    async def get_monthly_trend(
        self,
        user_id: UUID,
        *,
        start_date: datetime,
        end_date: datetime,
    ) -> list[MonthlyTrendItem]:
        stmt = select(
            TransactionModel.occurred_at,
            TransactionModel.type,
            TransactionModel.amount_minor,
        ).where(
            TransactionModel.user_id == user_id,
            TransactionModel.type.in_(
                [TransactionType.INCOME.value, TransactionType.EXPENSE.value]
            ),
            TransactionModel.occurred_at >= start_date,
            TransactionModel.occurred_at <= end_date,
        )
        rows = (await self._session.execute(stmt)).all()
        buckets: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for occurred_at, txn_type, amount_minor in rows:
            month_key = occurred_at.strftime("%Y-%m")
            if txn_type == TransactionType.INCOME.value:
                buckets[month_key][0] += int(amount_minor)
            else:
                buckets[month_key][1] += int(amount_minor)

        # Build complete month sequence from start_date to end_date
        items: list[MonthlyTrendItem] = []
        cur_year, cur_month = start_date.year, start_date.month
        end_ym = (end_date.year, end_date.month)
        while (cur_year, cur_month) <= end_ym:
            key = f"{cur_year:04d}-{cur_month:02d}"
            inc, exp = buckets.get(key, [0, 0])
            items.append(
                MonthlyTrendItem(
                    month=key,
                    income_minor=inc,
                    expense_minor=exp,
                    net_savings_minor=inc - exp,
                )
            )
            if cur_month == 12:
                cur_year += 1
                cur_month = 1
            else:
                cur_month += 1
        return items

    async def get_category_spent_for_range(
        self,
        user_id: UUID,
        *,
        category_id: UUID,
        start_date: datetime,
        end_date: datetime,
    ) -> int:
        stmt = select(TransactionModel).where(
            TransactionModel.user_id == user_id,
            TransactionModel.type == TransactionType.EXPENSE.value,
            TransactionModel.occurred_at >= start_date,
            TransactionModel.occurred_at < end_date,
        )
        txns = list((await self._session.execute(stmt)).scalars().all())
        if not txns:
            return 0

        txn_ids = [t.id for t in txns]
        splits_stmt = select(TransactionSplitModel).where(
            TransactionSplitModel.transaction_id.in_(txn_ids),
            TransactionSplitModel.user_id == user_id,
        )
        splits_by_txn: dict[UUID, list[TransactionSplitModel]] = defaultdict(list)
        for split in (await self._session.execute(splits_stmt)).scalars().all():
            splits_by_txn[split.transaction_id].append(split)

        total = 0
        for txn in txns:
            txn_splits = splits_by_txn.get(txn.id)
            if txn_splits:
                for s in txn_splits:
                    if s.category_id == category_id:
                        total += int(s.amount_minor)
            elif txn.category_id == category_id:
                total += int(txn.amount_minor)
        return total

    async def get_daily_expense_series(
        self,
        user_id: UUID,
        *,
        start_date: datetime | None = None,
    ) -> tuple[list[tuple[date, int]], dict[UUID | None, list[tuple[date, int]]]]:
        # Every forecast read runs this (it hashes the series, ADR-0015): plain columns instead of
        # ORM rows, and splits through a join instead of one bind parameter per transaction.
        expenses = [
            TransactionModel.user_id == user_id,
            TransactionModel.type == TransactionType.EXPENSE.value,
        ]
        if start_date is not None:
            expenses.append(TransactionModel.occurred_at >= start_date)

        txns = (
            await self._session.execute(
                select(
                    TransactionModel.id,
                    TransactionModel.occurred_at,
                    TransactionModel.amount_minor,
                    TransactionModel.category_id,
                ).where(*expenses)
            )
        ).all()
        if not txns:
            return [], {}

        splits_stmt = (
            select(
                TransactionSplitModel.transaction_id,
                TransactionSplitModel.category_id,
                TransactionSplitModel.amount_minor,
            )
            .join(TransactionModel, TransactionModel.id == TransactionSplitModel.transaction_id)
            .where(TransactionSplitModel.user_id == user_id, *expenses)
        )
        splits_by_txn: dict[UUID, list[tuple[UUID | None, int]]] = defaultdict(list)
        for txn_id, cat_id, amount in (await self._session.execute(splits_stmt)).all():
            splits_by_txn[txn_id].append((cat_id, int(amount)))

        total_by_day: dict[date, int] = defaultdict(int)
        cat_by_day: dict[UUID | None, dict[date, int]] = defaultdict(lambda: defaultdict(int))
        for txn in txns:
            d = txn.occurred_at.date()
            txn_splits = splits_by_txn.get(txn.id)
            if txn_splits:
                for split_category_id, amt in txn_splits:
                    total_by_day[d] += amt
                    cat_by_day[split_category_id][d] += amt
            else:
                amt = int(txn.amount_minor)
                total_by_day[d] += amt
                cat_by_day[txn.category_id][d] += amt

        total_series = sorted(total_by_day.items(), key=lambda x: x[0])
        cat_series = {
            cid: sorted(day_map.items(), key=lambda x: x[0]) for cid, day_map in cat_by_day.items()
        }
        return total_series, cat_series

    async def list_income_expense_events(
        self,
        user_id: UUID,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[tuple[datetime, TransactionType, int, str | None]]:
        stmt = select(
            TransactionModel.occurred_at,
            TransactionModel.type,
            TransactionModel.amount_minor,
            TransactionModel.merchant_norm,
            TransactionModel.merchant_raw,
        ).where(
            TransactionModel.user_id == user_id,
            TransactionModel.type.in_(
                [TransactionType.INCOME.value, TransactionType.EXPENSE.value]
            ),
            TransactionModel.occurred_at >= start_utc,
            TransactionModel.occurred_at < end_utc,
        )
        rows = (await self._session.execute(stmt)).all()
        events: list[tuple[datetime, TransactionType, int, str | None]] = []
        for occ, t, amount, norm, raw in rows:
            merchant = (norm or raw or "").strip() or None
            events.append((occ, TransactionType(t), int(amount), merchant))
        return events

    async def get_flow_edge_totals(
        self,
        user_id: UUID,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[FlowEdgeTotal]:
        stmt = select(TransactionModel).where(
            TransactionModel.user_id == user_id,
            TransactionModel.type.in_(
                [TransactionType.INCOME.value, TransactionType.EXPENSE.value]
            ),
            TransactionModel.occurred_at >= start_utc,
            TransactionModel.occurred_at < end_utc,
        )
        txns = list((await self._session.execute(stmt)).scalars().all())
        if not txns:
            return []

        expense_ids = [t.id for t in txns if t.type == TransactionType.EXPENSE.value]
        splits_by_txn: dict[UUID, list[TransactionSplitModel]] = defaultdict(list)
        if expense_ids:
            splits_stmt = select(TransactionSplitModel).where(
                TransactionSplitModel.transaction_id.in_(expense_ids),
                TransactionSplitModel.user_id == user_id,
            )
            for split in (await self._session.execute(splits_stmt)).scalars().all():
                splits_by_txn[split.transaction_id].append(split)

        # (kind, wallet_id, category_id) -> amount; expenses are split-aware, like the breakdown.
        totals: dict[tuple[FlowNodeKind, UUID, UUID | None], int] = defaultdict(int)
        for txn in txns:
            if txn.type == TransactionType.INCOME.value:
                totals[(FlowNodeKind.INCOME, txn.wallet_id, txn.category_id)] += int(
                    txn.amount_minor
                )
                continue
            txn_splits = splits_by_txn.get(txn.id)
            if txn_splits:
                for s in txn_splits:
                    totals[(FlowNodeKind.EXPENSE, txn.wallet_id, s.category_id)] += int(
                        s.amount_minor
                    )
            else:
                totals[(FlowNodeKind.EXPENSE, txn.wallet_id, txn.category_id)] += int(
                    txn.amount_minor
                )

        wallet_ids = {w for _, w, _ in totals}
        wallet_names: dict[UUID, str] = {}
        wallets_stmt = select(WalletModel.id, WalletModel.name).where(
            WalletModel.id.in_(wallet_ids), WalletModel.user_id == user_id
        )
        for wid, wname in (await self._session.execute(wallets_stmt)).all():
            wallet_names[wid] = wname

        cat_ids = {c for _, _, c in totals if c is not None}
        cat_names: dict[UUID, str] = {}
        if cat_ids:
            cats_stmt = select(CategoryModel.id, CategoryModel.name).where(
                CategoryModel.id.in_(cat_ids),
                or_(CategoryModel.is_system.is_(True), CategoryModel.user_id == user_id),
            )
            for cid, cname in (await self._session.execute(cats_stmt)).all():
                cat_names[cid] = cname

        edges = [
            FlowEdgeTotal(
                kind=kind,
                wallet_id=wid,
                wallet_name=wallet_names.get(wid, "Wallet"),
                category_id=cid,
                category_name=cat_names.get(cid, "Uncategorized") if cid else "Uncategorized",
                amount_minor=amount,
            )
            for (kind, wid, cid), amount in totals.items()
            if amount > 0
        ]
        edges.sort(key=lambda e: (e.kind.value, -e.amount_minor, e.category_name))
        return edges
