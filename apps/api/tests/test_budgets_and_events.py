from datetime import UTC, datetime

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_budgets_rollover_thresholds_and_event_bus_notifications(
    client: AsyncClient,
) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "budget_user@example.in", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    wallet = (
        await client.post(
            "/api/v1/wallets",
            headers=headers,
            json={"name": "Bank", "type": "bank", "opening_balance_minor": 500000},
        )
    ).json()
    cat = (
        await client.post("/api/v1/categories", headers=headers, json={"name": "Groceries"})
    ).json()

    # November 2026 budget: 10,000 paise
    b_nov = (
        await client.post(
            "/api/v1/budgets",
            headers=headers,
            json={
                "category_id": cat["id"],
                "month": "2026-11",
                "amount_minor": 10000,
                "rollover_enabled": False,
            },
        )
    ).json()
    assert b_nov["effective_amount_minor"] == 10000

    # Duplicate budget for same category & month -> 409
    dup = await client.post(
        "/api/v1/budgets",
        headers=headers,
        json={
            "category_id": cat["id"],
            "month": "2026-11",
            "amount_minor": 10000,
        },
    )
    assert dup.status_code == 409

    # Spend 4,000 in Nov -> 6,000 remaining
    await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": wallet["id"],
            "amount_minor": 4000,
            "type": "expense",
            "category_id": cat["id"],
            "occurred_at": datetime(2026, 11, 15, 12, 0, tzinfo=UTC).isoformat(),
        },
    )

    # December 2026 budget with rollover_enabled=True: 10,000 + 6,000 rollover = 16,000
    b_dec = (
        await client.post(
            "/api/v1/budgets",
            headers=headers,
            json={
                "category_id": cat["id"],
                "month": "2026-12",
                "amount_minor": 10000,
                "rollover_enabled": True,
            },
        )
    ).json()
    assert b_dec["rollover_minor"] == 6000
    assert b_dec["effective_amount_minor"] == 16000
    assert b_dec["alert_level"] == "none"

    # Spend 12,800 in Dec (80% of 16,000) -> triggers 80% notification via event bus
    await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": wallet["id"],
            "amount_minor": 12800,
            "type": "expense",
            "category_id": cat["id"],
            "occurred_at": datetime(2026, 12, 5, 12, 0, tzinfo=UTC).isoformat(),
        },
    )

    b_dec_80 = (await client.get(f"/api/v1/budgets/{b_dec['id']}", headers=headers)).json()
    assert b_dec_80["alert_level"] == "warning_80"
    assert b_dec_80["percentage_used"] == 80.0

    notifs = (await client.get("/api/v1/notifications", headers=headers)).json()
    assert len(notifs) == 1
    assert notifs[0]["type"] == "budget_threshold_80"
    assert notifs[0]["is_read"] is False

    # Mark notification read
    read_res = await client.patch(f"/api/v1/notifications/{notifs[0]['id']}/read", headers=headers)
    assert read_res.status_code == 200
    assert read_res.json()["is_read"] is True

    # Spend another 4,000 in Dec (total 16,800 >= 16,000) -> triggers 100% notification
    await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": wallet["id"],
            "amount_minor": 4000,
            "type": "expense",
            "category_id": cat["id"],
            "occurred_at": datetime(2026, 12, 6, 12, 0, tzinfo=UTC).isoformat(),
        },
    )

    b_dec_100 = (await client.get(f"/api/v1/budgets/{b_dec['id']}", headers=headers)).json()
    assert b_dec_100["alert_level"] == "exceeded_100"

    notifs_after = (await client.get("/api/v1/notifications", headers=headers)).json()
    assert {n["type"] for n in notifs_after} == {
        "budget_threshold_80",
        "budget_threshold_100",
    }

    # Update & delete budget
    upd = await client.patch(
        f"/api/v1/budgets/{b_nov['id']}",
        headers=headers,
        json={"amount_minor": 12000},
    )
    assert upd.status_code == 200
    assert upd.json()["amount_minor"] == 12000

    del_res = await client.delete(f"/api/v1/budgets/{b_nov['id']}", headers=headers)
    assert del_res.status_code == 204
