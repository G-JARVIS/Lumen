"""Phase 9 / Stage 0.2–0.3 — per-day totals (user timezone) and Sankey money flows."""

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.repositories.models import UserModel
from tests.test_ml_pipeline import _register_and_create_wallet, _seed_categories_and_get_map


async def _txn(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    wallet_id: str,
    amount: int,
    type_: str,
    occurred_at: str,
    category_id: str | None = None,
    splits: list[dict[str, object]] | None = None,
    merchant: str = "Test Merchant",
) -> dict[str, object]:
    body: dict[str, object] = {
        "wallet_id": wallet_id,
        "amount_minor": amount,
        "type": type_,
        "occurred_at": occurred_at,
        "merchant_raw": merchant,
    }
    if category_id:
        body["category_id"] = category_id
    if splits:
        body["splits"] = splits
    res = await client.post("/api/v1/transactions", json=body, headers=headers)
    assert res.status_code == 201, res.text
    out: dict[str, object] = res.json()
    return out


@pytest.mark.asyncio
async def test_daily_buckets_by_user_timezone_and_fills_gaps(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers, wallet = await _register_and_create_wallet(client, "daily_tz@example.in")
    food = str(cats["Food & Dining"])

    # IST = UTC+5:30. 18:00Z is 23:30 on 1 Jun IST; 19:00Z is 00:30 on 2 Jun IST.
    await _txn(
        client,
        headers,
        wallet_id=wallet,
        amount=10_000,
        type_="expense",
        occurred_at="2026-06-01T18:00:00Z",
        category_id=food,
    )
    await _txn(
        client,
        headers,
        wallet_id=wallet,
        amount=25_000,
        type_="expense",
        occurred_at="2026-06-01T19:00:00Z",
        category_id=food,
    )
    await _txn(
        client,
        headers,
        wallet_id=wallet,
        amount=500_000,
        type_="income",
        occurred_at="2026-06-03T06:00:00Z",
    )

    res = await client.get(
        "/api/v1/analytics/daily?start_date=2026-05-31&end_date=2026-06-03", headers=headers
    )
    assert res.status_code == 200, res.text
    days = {d["day"]: d for d in res.json()}
    assert list(days) == ["2026-05-31", "2026-06-01", "2026-06-02", "2026-06-03"]
    assert days["2026-05-31"] == {
        "day": "2026-05-31",
        "income_minor": 0,
        "expense_minor": 0,
        "transaction_count": 0,
        "top_merchant": None,
    }
    assert days["2026-06-01"]["expense_minor"] == 10_000
    assert days["2026-06-02"]["expense_minor"] == 25_000
    assert days["2026-06-03"]["income_minor"] == 500_000
    assert days["2026-06-03"]["transaction_count"] == 1

    # Same data, user switched to UTC: both expenses now fall on 1 Jun.
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    async with session_factory() as session:
        await session.execute(
            update(UserModel).where(UserModel.id == UUID(me["id"])).values(timezone="UTC")
        )
        await session.commit()
    res_utc = await client.get(
        "/api/v1/analytics/daily?start_date=2026-06-01&end_date=2026-06-02", headers=headers
    )
    utc_days = {d["day"]: d["expense_minor"] for d in res_utc.json()}
    assert utc_days == {"2026-06-01": 35_000, "2026-06-02": 0}


@pytest.mark.asyncio
async def test_daily_excludes_transfers_and_validates_range(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    await _seed_categories_and_get_map(session_factory)
    headers, wallet = await _register_and_create_wallet(client, "daily_rules@example.in")
    cash = await client.post(
        "/api/v1/wallets",
        json={"name": "Cash", "type": "cash", "opening_balance_minor": 0},
        headers=headers,
    )
    tr = await client.post(
        f"/api/v1/wallets/{wallet}/transfer",
        json={
            "to_wallet_id": cash.json()["id"],
            "amount_minor": 20_000,
            "occurred_at": "2026-06-05T06:00:00Z",
        },
        headers=headers,
    )
    assert tr.status_code == 201, tr.text

    res = await client.get(
        "/api/v1/analytics/daily?start_date=2026-06-05&end_date=2026-06-05", headers=headers
    )
    assert res.json() == [
        {
            "day": "2026-06-05",
            "income_minor": 0,
            "expense_minor": 0,
            "transaction_count": 0,
            "top_merchant": None,
        }
    ]

    backwards = await client.get(
        "/api/v1/analytics/daily?start_date=2026-06-05&end_date=2026-06-01", headers=headers
    )
    assert backwards.status_code == 422
    assert backwards.json()["error"]["code"] == "ANALYTICS_INVALID_RANGE"
    too_long = await client.get(
        "/api/v1/analytics/daily?start_date=2025-01-01&end_date=2026-06-01", headers=headers
    )
    assert too_long.status_code == 422
    assert too_long.json()["error"]["code"] == "ANALYTICS_RANGE_TOO_LONG"

    default = await client.get("/api/v1/analytics/daily", headers=headers)
    assert default.status_code == 200
    assert len(default.json()) == 90


@pytest.mark.asyncio
async def test_daily_top_merchant_is_largest_spend_per_local_day(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers, wallet = await _register_and_create_wallet(client, "daily_top@example.in")
    other_headers, other_wallet = await _register_and_create_wallet(
        client, "daily_top_other@example.in"
    )
    food = str(cats["Food & Dining"])

    async def spend(amount: int, at: str, merchant: str, *, mine: bool = True) -> None:
        await _txn(
            client,
            headers if mine else other_headers,
            wallet_id=wallet if mine else other_wallet,
            amount=amount,
            type_="expense",
            occurred_at=at,
            category_id=food,
            merchant=merchant,
        )

    # 10 Jun (IST): Zomato 2 x 30_000 = 60_000 beats one 50_000 Amazon order.
    await spend(30_000, "2026-06-10T04:00:00Z", "Zomato")
    await spend(30_000, "2026-06-10T08:00:00Z", "Zomato")
    await spend(50_000, "2026-06-10T09:00:00Z", "Amazon")
    # 11 Jun: a tie breaks alphabetically; a big income does not count as a merchant.
    await spend(20_000, "2026-06-11T05:00:00Z", "Uber")
    await spend(20_000, "2026-06-11T06:00:00Z", "Bigbasket")
    await _txn(
        client,
        headers,
        wallet_id=wallet,
        amount=900_000,
        type_="income",
        occurred_at="2026-06-11T07:00:00Z",
        merchant="Employer",
    )
    # 12 Jun: income only, so there is no top merchant.
    await _txn(
        client,
        headers,
        wallet_id=wallet,
        amount=10_000,
        type_="income",
        occurred_at="2026-06-12T07:00:00Z",
        merchant="Refund Co",
    )
    # Another user's huge spend on 10 Jun must never leak into this user's days.
    await spend(9_000_000, "2026-06-10T05:00:00Z", "Leaky Merchant", mine=False)

    res = await client.get(
        "/api/v1/analytics/daily?start_date=2026-06-09&end_date=2026-06-12", headers=headers
    )
    assert res.status_code == 200, res.text
    top = {d["day"]: d["top_merchant"] for d in res.json()}
    assert top == {
        "2026-06-09": None,
        "2026-06-10": "zomato",
        "2026-06-11": "bigbasket",
        "2026-06-12": None,
    }
    other = await client.get(
        "/api/v1/analytics/daily?start_date=2026-06-10&end_date=2026-06-10",
        headers=other_headers,
    )
    assert other.json()[0]["top_merchant"] == "leaky merchant"


@pytest.mark.asyncio
async def test_flows_income_to_wallet_to_split_aware_categories(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers, bank = await _register_and_create_wallet(client, "flows@example.in")
    salary = await client.post("/api/v1/categories", json={"name": "Salary"}, headers=headers)
    assert salary.status_code == 201, salary.text
    salary_id = salary.json()["id"]
    food, groceries = str(cats["Food & Dining"]), str(cats["Groceries"])

    await _txn(
        client,
        headers,
        wallet_id=bank,
        amount=1_000_000,
        type_="income",
        occurred_at="2026-06-01T05:00:00Z",
        category_id=salary_id,
        merchant="Employer",
    )
    await _txn(
        client,
        headers,
        wallet_id=bank,
        amount=30_000,
        type_="expense",
        occurred_at="2026-06-02T05:00:00Z",
        category_id=food,
        merchant="Swiggy",
    )
    await _txn(
        client,
        headers,
        wallet_id=bank,
        amount=50_000,
        type_="expense",
        occurred_at="2026-06-03T05:00:00Z",
        merchant="Big Bazaar",
        splits=[
            {"category_id": groceries, "amount_minor": 35_000},
            {"category_id": food, "amount_minor": 15_000},
        ],
    )
    cash = await client.post(
        "/api/v1/wallets",
        json={"name": "Cash", "type": "cash", "opening_balance_minor": 0},
        headers=headers,
    )
    await client.post(
        f"/api/v1/wallets/{bank}/transfer",
        json={
            "to_wallet_id": cash.json()["id"],
            "amount_minor": 40_000,
            "occurred_at": "2026-06-04T05:00:00Z",
        },
        headers=headers,
    )

    res = await client.get(
        "/api/v1/analytics/flows?start_date=2026-06-01&end_date=2026-06-30", headers=headers
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["total_income_minor"] == 1_000_000
    assert data["total_expense_minor"] == 80_000

    nodes = {n["id"]: n for n in data["nodes"]}
    links = {(lk["source"], lk["target"]): lk["amount_minor"] for lk in data["links"]}
    income_node, wallet_node = f"income:{salary_id}", f"wallet:{bank}"
    assert nodes[income_node]["kind"] == "income" and nodes[income_node]["label"] == "Salary"
    assert links[(income_node, wallet_node)] == 1_000_000
    assert links[(wallet_node, f"expense:{food}")] == 45_000  # 30,000 + 15,000 split
    assert links[(wallet_node, f"expense:{groceries}")] == 35_000
    assert nodes[wallet_node]["total_minor"] == 1_000_000  # max(inflow, outflow)
    # Transfers never appear; the cash wallet had no income/expense so it has no node.
    assert f"wallet:{cash.json()['id']}" not in nodes
    assert [n["kind"] for n in data["nodes"]] == sorted(
        (n["kind"] for n in data["nodes"]), key=["income", "wallet", "expense"].index
    )


@pytest.mark.asyncio
async def test_isolation_daily_and_flows_are_user_scoped(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers_a, wallet_a = await _register_and_create_wallet(client, "iso_daily_a@example.in")
    headers_b, _ = await _register_and_create_wallet(client, "iso_daily_b@example.in")
    await _txn(
        client,
        headers_a,
        wallet_id=wallet_a,
        amount=99_000,
        type_="expense",
        occurred_at="2026-06-10T06:00:00Z",
        category_id=str(cats["Shopping"]),
    )
    await _txn(
        client,
        headers_a,
        wallet_id=wallet_a,
        amount=700_000,
        type_="income",
        occurred_at="2026-06-10T07:00:00Z",
    )

    q = "start_date=2026-06-01&end_date=2026-06-30"
    a_daily = (await client.get(f"/api/v1/analytics/daily?{q}", headers=headers_a)).json()
    assert sum(d["expense_minor"] for d in a_daily) == 99_000

    b_daily = (await client.get(f"/api/v1/analytics/daily?{q}", headers=headers_b)).json()
    assert len(b_daily) == 30
    assert all(
        d["income_minor"] == 0
        and d["expense_minor"] == 0
        and d["transaction_count"] == 0
        and d["top_merchant"] is None
        for d in b_daily
    )
    b_flows = (await client.get(f"/api/v1/analytics/flows?{q}", headers=headers_b)).json()
    assert b_flows["nodes"] == [] and b_flows["links"] == []
    assert b_flows["total_income_minor"] == 0 and b_flows["total_expense_minor"] == 0
    assert all(wallet_a not in n["id"] for n in b_flows["nodes"])
