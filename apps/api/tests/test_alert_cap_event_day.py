"""Daily alert cap is keyed on the transaction's calendar day in the user's timezone."""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from ml.models.anomaly.interface import load_anomaly_thresholds  # type: ignore[import-not-found]
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings
from lumen_api.repositories.models import CategoryModel, InsightModel, TransactionModel
from lumen_api.services.factories import build_insight_service
from lumen_api.services.insight_service import event_day_window_utc

IST = ZoneInfo("Asia/Kolkata")
_CATEGORIES = (
    "Food & Dining",
    "Groceries",
    "Transport",
    "Shopping",
    "Bills & Utilities",
    "Entertainment",
    "Health",
    "Healthcare",
    "Travel",
    "Education",
    "Housing & Rent",
    "Rent",
    "Investments",
    "Others",
)


def test_event_day_window_uses_user_timezone_not_utc_date() -> None:
    # 2026-06-01 20:00 UTC is 2026-06-02 01:30 IST -> belongs to the IST day of June 2
    start, end = event_day_window_utc(datetime(2026, 6, 1, 20, 0, tzinfo=UTC), IST)
    assert start == datetime(2026, 6, 1, 18, 30, tzinfo=UTC)
    assert end == datetime(2026, 6, 2, 18, 30, tzinfo=UTC)
    # Naive datetimes (SQLite round-trip) are treated as UTC
    assert event_day_window_utc(datetime(2026, 6, 1, 20, 0), IST) == (start, end)


async def _insights_by_event_day(
    session_factory: async_sessionmaker[AsyncSession], user_id: UUID
) -> tuple[list[UUID], Counter[date]]:
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(InsightModel.id, TransactionModel.occurred_at)
                .join(TransactionModel, TransactionModel.id == InsightModel.txn_id)
                .where(InsightModel.user_id == user_id)
            )
        ).all()
    per_day: Counter[date] = Counter()
    for _iid, occurred_at in rows:
        aware = occurred_at if occurred_at.tzinfo else occurred_at.replace(tzinfo=UTC)
        per_day[aware.astimezone(IST).date()] += 1
    return sorted(r[0] for r in rows), per_day


@pytest.mark.asyncio
async def test_backdated_90_day_import_caps_per_event_day_and_rerun_is_idempotent(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    # Seed system categories so ML categorisation resolves to real categories (not "Others")
    async with session_factory() as session:
        for name in _CATEGORIES:
            session.add(CategoryModel(name=name, is_system=True, user_id=None))
        await session.commit()
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "cap_90d@example.in", "password": "StrongPassword123!", "full_name": "Cap"},
    )
    assert reg.status_code == 201
    user_id = UUID(reg.json()["user"]["id"])
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    body = {"days": 90, "persona": "salaried", "seed": 7, "start_date": "2026-06-01"}
    sim = await client.post("/api/v1/demo/simulate", json=body, headers=headers)
    assert sim.status_code in (200, 201), sim.text
    assert sim.json()["imported_rows"] > 300

    ids_first, per_day = await _insights_by_event_day(session_factory, user_id)
    cap = load_anomaly_thresholds().daily_alert_cap_per_user
    print(
        f"\n90-day import: {len(ids_first)} insights over {len(per_day)} event days; "
        f"max/day={max(per_day.values())}; per-day={dict(sorted(per_day.items()))}"
    )
    assert max(per_day.values()) <= cap
    # Wall-clock capping would have allowed at most `cap` insights for the whole import
    assert len(ids_first) > cap
    assert len(per_day) > 1

    # Overflow one backdated day: 4 duplicate-charge pairs on 2026-07-15 (IST) -> exactly `cap`
    wallets = (await client.get("/api/v1/wallets", headers=headers)).json()
    wallet_id = wallets[0]["id"]
    day_ist = date(2026, 7, 15)
    for i, merchant in enumerate(("Croma", "Decathlon", "Reliance Digital", "Lifestyle")):
        base = datetime(2026, 7, 15, 4, 30, tzinfo=UTC) + timedelta(hours=i)  # 10:00 IST + i h
        for minutes in (0, 10):
            r = await client.post(
                "/api/v1/transactions",
                json={
                    "wallet_id": wallet_id,
                    "amount_minor": 125_000 + i * 1_000,
                    "type": "expense",
                    "merchant_raw": merchant,
                    "occurred_at": (base + timedelta(minutes=minutes)).isoformat(),
                },
                headers=headers,
            )
            assert r.status_code == 201, r.text
    ids_first, per_day = await _insights_by_event_day(session_factory, user_id)
    print(f"after same-day overflow: {per_day[day_ist]} insights on {day_ist}")
    assert per_day[day_ist] == cap

    # Re-running the import is idempotent (all rows deduplicated, no new insights)
    again = await client.post("/api/v1/demo/simulate", json=body, headers=headers)
    assert again.json()["imported_rows"] == 0
    # Re-running analysis over every transaction is idempotent too
    async with session_factory() as session:
        txn_ids = (
            (
                await session.execute(
                    select(TransactionModel.id).where(TransactionModel.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        svc = build_insight_service(session, Settings(ml_celery_enabled=False))
        for tid in txn_ids:
            await svc.analyze_transaction(user_id=user_id, transaction_id=tid)
    ids_second, per_day_second = await _insights_by_event_day(session_factory, user_id)
    assert ids_second == ids_first
    assert per_day_second == per_day


async def _user_with_wallet(client: AsyncClient, email: str) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Iso"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    w = await client.post(
        "/api/v1/wallets",
        json={"name": "UPI", "type": "upi", "currency": "INR", "opening_balance_minor": 9_000_000},
        headers=headers,
    )
    return headers, w.json()["id"]


@pytest.mark.asyncio
async def test_alert_cap_is_per_user_isolation(client: AsyncClient) -> None:
    """User B's alerts on a day never consume User A's daily cap (and vice versa)."""
    cap = load_anomaly_thresholds().daily_alert_cap_per_user
    users = [await _user_with_wallet(client, f"cap_iso_{c}@example.in") for c in "ab"]
    for headers, wallet_id in users:
        for i, merchant in enumerate(("Croma", "Decathlon", "Lifestyle")):
            base = datetime(2026, 7, 15, 4, 30, tzinfo=UTC) + timedelta(hours=i)
            for minutes in (0, 10):
                r = await client.post(
                    "/api/v1/transactions",
                    json={
                        "wallet_id": wallet_id,
                        "amount_minor": 125_000 + i * 1_000,
                        "type": "expense",
                        "merchant_raw": merchant,
                        "occurred_at": (base + timedelta(minutes=minutes)).isoformat(),
                    },
                    headers=headers,
                )
                assert r.status_code == 201
    for headers, _ in users:
        items = (await client.get("/api/v1/insights?limit=100", headers=headers)).json()
        assert len(items) == cap
