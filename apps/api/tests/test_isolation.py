import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_user_a_cannot_read_user_b_wallets(client: AsyncClient) -> None:
    # Register User A
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={"email": "usera@example.in", "password": "Password123!", "full_name": "User A"},
    )
    assert reg_a.status_code == 201
    token_a = reg_a.json()["access_token"]

    # Register User B
    reg_b = await client.post(
        "/api/v1/auth/register",
        json={"email": "userb@example.in", "password": "Password123!", "full_name": "User B"},
    )
    assert reg_b.status_code == 201
    token_b = reg_b.json()["access_token"]

    # User A creates a wallet
    wallet_a_res = await client.post(
        "/api/v1/wallets",
        headers={"Authorization": f"Bearer {token_a}"},
        json={
            "name": "HDFC Savings",
            "type": "bank",
            "currency": "INR",
            "opening_balance_minor": 500000,
        },
    )
    assert wallet_a_res.status_code == 201
    wallet_a_id = wallet_a_res.json()["id"]

    # User B creates their own wallet
    wallet_b_res = await client.post(
        "/api/v1/wallets",
        headers={"Authorization": f"Bearer {token_b}"},
        json={
            "name": "GPay UPI",
            "type": "upi",
            "currency": "INR",
            "opening_balance_minor": 10000,
        },
    )
    assert wallet_b_res.status_code == 201
    wallet_b_id = wallet_b_res.json()["id"]

    # User B lists wallets -> only sees User B's wallet
    list_b = await client.get(
        "/api/v1/wallets",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert list_b.status_code == 200
    wallet_ids_for_b = {w["id"] for w in list_b.json()}
    assert wallet_b_id in wallet_ids_for_b
    assert wallet_a_id not in wallet_ids_for_b

    # User B cannot read User A's wallet by ID
    get_a_as_b = await client.get(
        f"/api/v1/wallets/{wallet_a_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert get_a_as_b.status_code == 404
    assert get_a_as_b.json()["error"]["code"] == "WALLET_NOT_FOUND"

    # User A cannot read User B's wallet by ID
    get_b_as_a = await client.get(
        f"/api/v1/wallets/{wallet_b_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert get_b_as_a.status_code == 404


@pytest.mark.asyncio
async def test_user_a_cannot_access_user_b_transactions_budgets_or_goals(
    client: AsyncClient,
) -> None:
    reg_a = await client.post(
        "/api/v1/auth/register",
        json={"email": "iso_a@example.in", "password": "Password123!"},
    )
    token_a = reg_a.json()["access_token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    reg_b = await client.post(
        "/api/v1/auth/register",
        json={"email": "iso_b@example.in", "password": "Password123!"},
    )
    token_b = reg_b.json()["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    wallet_a = (
        await client.post(
            "/api/v1/wallets",
            headers=headers_a,
            json={"name": "A Bank", "type": "bank", "opening_balance_minor": 100000},
        )
    ).json()
    cat_a = (
        await client.post("/api/v1/categories", headers=headers_a, json={"name": "A Food"})
    ).json()
    txn_a = (
        await client.post(
            "/api/v1/transactions",
            headers=headers_a,
            json={
                "wallet_id": wallet_a["id"],
                "amount_minor": 5000,
                "type": "expense",
                "category_id": cat_a["id"],
            },
        )
    ).json()
    budget_a = (
        await client.post(
            "/api/v1/budgets",
            headers=headers_a,
            json={"category_id": cat_a["id"], "month": "2026-12", "amount_minor": 20000},
        )
    ).json()
    goal_a = (
        await client.post(
            "/api/v1/goals",
            headers=headers_a,
            json={"name": "A Goal", "target_amount_minor": 50000},
        )
    ).json()

    # User B cannot read/update/delete User A's transaction, budget, or goal
    assert (
        await client.get(f"/api/v1/transactions/{txn_a['id']}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/transactions/{txn_a['id']}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/budgets/{budget_a['id']}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/budgets/{budget_a['id']}", headers=headers_b)
    ).status_code == 404
    assert (await client.get(f"/api/v1/goals/{goal_a['id']}", headers=headers_b)).status_code == 404
    assert (
        await client.post(
            f"/api/v1/goals/{goal_a['id']}/contributions",
            headers=headers_b,
            json={"amount_minor": 1000},
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/wallets/{wallet_a['id']}/transfer",
            headers=headers_b,
            json={"to_wallet_id": wallet_a["id"], "amount_minor": 1000},
        )
    ).status_code in (404, 422)


@pytest.mark.asyncio
async def test_user_b_cannot_see_or_use_user_a_notifications_or_categories(
    client: AsyncClient,
) -> None:
    headers = []
    for email in ("iso_a@example.in", "iso_b@example.in"):
        res = await client.post(
            "/api/v1/auth/register", json={"email": email, "password": "Password123!"}
        )
        headers.append({"Authorization": f"Bearer {res.json()['access_token']}"})
    headers_a, headers_b = headers

    category = (
        await client.post("/api/v1/categories", headers=headers_a, json={"name": "A Private"})
    ).json()
    wallet = (
        await client.post(
            "/api/v1/wallets",
            headers=headers_a,
            json={"name": "A Bank", "type": "bank", "opening_balance_minor": 100_000},
        )
    ).json()
    await client.post(
        "/api/v1/budgets",
        headers=headers_a,
        json={"category_id": category["id"], "month": "2026-12", "amount_minor": 10_000},
    )
    spend = {
        "wallet_id": wallet["id"],
        "amount_minor": 9_000,  # 90% of the budget: raises a notification
        "type": "expense",
        "category_id": category["id"],
        "occurred_at": "2026-12-05T10:00:00Z",
    }
    assert (
        await client.post("/api/v1/transactions", headers=headers_a, json=spend)
    ).status_code == 201
    notes = (await client.get("/api/v1/notifications", headers=headers_a)).json()
    assert len(notes) == 1

    # Notifications: not listed for B, and B cannot mark A's as read.
    assert (await client.get("/api/v1/notifications", headers=headers_b)).json() == []
    read = await client.patch(f"/api/v1/notifications/{notes[0]['id']}/read", headers=headers_b)
    assert read.status_code == 404
    after = (await client.get("/api/v1/notifications", headers=headers_a)).json()
    assert after[0]["is_read"] is False

    # Categories: not listed for B, and B cannot file a transaction or a budget under A's.
    listed = (await client.get("/api/v1/categories", headers=headers_b)).json()
    assert category["id"] not in {c["id"] for c in listed}
    wallet_b = (
        await client.post(
            "/api/v1/wallets", headers=headers_b, json={"name": "B Bank", "type": "bank"}
        )
    ).json()
    used = await client.post(
        "/api/v1/transactions", headers=headers_b, json={**spend, "wallet_id": wallet_b["id"]}
    )
    assert used.status_code == 404
    budget = await client.post(
        "/api/v1/budgets",
        headers=headers_b,
        json={"category_id": category["id"], "month": "2026-12", "amount_minor": 10_000},
    )
    assert budget.status_code == 404
