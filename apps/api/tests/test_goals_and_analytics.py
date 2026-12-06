from datetime import UTC, datetime

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_goals_contributions_and_analytics(client: AsyncClient) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "goal_analytics@example.in", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    w1 = (
        await client.post(
            "/api/v1/wallets",
            headers=headers,
            json={"name": "Bank", "type": "bank", "opening_balance_minor": 100000},
        )
    ).json()
    w2 = (
        await client.post(
            "/api/v1/wallets",
            headers=headers,
            json={"name": "Savings", "type": "savings", "opening_balance_minor": 50000},
        )
    ).json()
    cat_food = (
        await client.post("/api/v1/categories", headers=headers, json={"name": "Food"})
    ).json()
    cat_rent = (
        await client.post("/api/v1/categories", headers=headers, json={"name": "Rent"})
    ).json()

    # Goals CRUD + contributions linked to wallet
    goal = (
        await client.post(
            "/api/v1/goals",
            headers=headers,
            json={"name": "Emergency Fund", "target_amount_minor": 100000},
        )
    ).json()
    assert goal["current_amount_minor"] == 0
    assert goal["status"] == "active"

    c1 = (
        await client.post(
            f"/api/v1/goals/{goal['id']}/contributions",
            headers=headers,
            json={"wallet_id": w2["id"], "amount_minor": 40000, "note": "Initial"},
        )
    ).json()
    assert c1["wallet_id"] == w2["id"]

    goal_mid = (await client.get(f"/api/v1/goals/{goal['id']}", headers=headers)).json()
    assert goal_mid["current_amount_minor"] == 40000
    assert goal_mid["progress_percent"] == 40.0

    # Complete goal
    await client.post(
        f"/api/v1/goals/{goal['id']}/contributions",
        headers=headers,
        json={"wallet_id": w2["id"], "amount_minor": 60000},
    )
    goal_done = (await client.get(f"/api/v1/goals/{goal['id']}", headers=headers)).json()
    assert goal_done["current_amount_minor"] == 100000
    assert goal_done["status"] == "completed"

    contribs = (
        await client.get(f"/api/v1/goals/{goal['id']}/contributions", headers=headers)
    ).json()
    assert len(contribs) == 2

    # Transactions for analytics (income, split expense, transfer)
    dt1 = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    dt2 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": w1["id"],
            "amount_minor": 200000,
            "type": "income",
            "occurred_at": dt2.isoformat(),
        },
    )
    await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": w1["id"],
            "amount_minor": 50000,
            "type": "expense",
            "occurred_at": dt2.isoformat(),
            "splits": [
                {"category_id": cat_food["id"], "amount_minor": 20000},
                {"category_id": cat_rent["id"], "amount_minor": 30000},
            ],
        },
    )
    await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": w1["id"],
            "amount_minor": 10000,
            "type": "expense",
            "category_id": cat_food["id"],
            "occurred_at": dt1.isoformat(),
        },
    )
    # Transfer should NOT change net worth or income/expense totals
    await client.post(
        f"/api/v1/wallets/{w1['id']}/transfer",
        headers=headers,
        json={"to_wallet_id": w2["id"], "amount_minor": 25000, "occurred_at": dt2.isoformat()},
    )

    summary = (await client.get("/api/v1/analytics/summary", headers=headers)).json()
    assert summary["total_income_minor"] == 200000
    assert summary["total_expense_minor"] == 60000
    assert summary["net_savings_minor"] == 140000
    assert summary["savings_rate_percent"] == 70.0
    # Opening (100000 + 50000) + income (200000) - expense (60000) = 290000
    assert summary["net_worth_minor"] == 290000

    breakdown = (await client.get("/api/v1/analytics/category-breakdown", headers=headers)).json()
    by_name = {item["category_name"]: item["total_amount_minor"] for item in breakdown}
    assert by_name["Food"] == 30000
    assert by_name["Rent"] == 30000

    trend_res = await client.get(
        "/api/v1/analytics/monthly-trend",
        headers=headers,
        params={"start_date": dt1.isoformat(), "end_date": dt2.isoformat()},
    )
    assert trend_res.status_code == 200
    trend = trend_res.json()
    assert [m["month"] for m in trend] == ["2026-11", "2026-12"]
    assert trend[0]["expense_minor"] == 10000
    assert trend[1]["income_minor"] == 200000
    assert trend[1]["expense_minor"] == 50000

    # Default monthly-trend (months=6)
    default_trend = await client.get("/api/v1/analytics/monthly-trend?months=3", headers=headers)
    assert default_trend.status_code == 200
    assert len(default_trend.json()) == 3

    # Goal list, update, delete contribution, delete goal
    goals_list = (await client.get("/api/v1/goals", headers=headers)).json()
    assert len(goals_list) == 1

    upd_goal = await client.patch(
        f"/api/v1/goals/{goal['id']}",
        headers=headers,
        json={"name": "Emergency Reserve", "target_amount_minor": 120000},
    )
    assert upd_goal.status_code == 200
    assert upd_goal.json()["name"] == "Emergency Reserve"

    del_contrib = await client.delete(
        f"/api/v1/goals/{goal['id']}/contributions/{c1['id']}", headers=headers
    )
    assert del_contrib.status_code == 204

    del_goal = await client.delete(f"/api/v1/goals/{goal['id']}", headers=headers)
    assert del_goal.status_code == 204
