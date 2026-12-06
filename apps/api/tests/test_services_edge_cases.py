from datetime import UTC, datetime
from uuid import uuid4

import pytest
from httpx import AsyncClient


async def _auth_headers(client: AsyncClient, email: str) -> dict[str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Password123!"},
    )
    assert reg.status_code == 201
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


@pytest.mark.asyncio
async def test_core_finance_validation_and_edge_cases(client: AsyncClient) -> None:
    headers = await _auth_headers(client, "edge_cases@example.in")

    # Category edge cases
    bad_cat = await client.post("/api/v1/categories", headers=headers, json={"name": "   "})
    assert bad_cat.status_code == 422

    missing_parent = await client.post(
        "/api/v1/categories",
        headers=headers,
        json={"name": "Sub", "parent_id": str(uuid4())},
    )
    assert missing_parent.status_code == 404

    parent_cat = (
        await client.post("/api/v1/categories", headers=headers, json={"name": "Living"})
    ).json()
    sub_cat = await client.post(
        "/api/v1/categories",
        headers=headers,
        json={"name": "Utilities", "parent_id": parent_cat["id"]},
    )
    assert sub_cat.status_code == 201
    cats_list = await client.get("/api/v1/categories", headers=headers)
    assert len(cats_list.json()) >= 2

    # Wallet edge cases
    w_inr = (
        await client.post(
            "/api/v1/wallets",
            headers=headers,
            json={"name": "INR Bank", "type": "bank", "currency": "INR"},
        )
    ).json()
    w_usd = (
        await client.post(
            "/api/v1/wallets",
            headers=headers,
            json={"name": "USD Bank", "type": "bank", "currency": "USD"},
        )
    ).json()

    # Currency mismatch on transfer
    mismatch = await client.post(
        f"/api/v1/wallets/{w_inr['id']}/transfer",
        headers=headers,
        json={"to_wallet_id": w_usd["id"], "amount_minor": 1000},
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "TRANSFER_CURRENCY_MISMATCH"

    # Empty wallet name on patch & delete missing wallet
    bad_w_patch = await client.patch(
        f"/api/v1/wallets/{w_inr['id']}",
        headers=headers,
        json={"name": "   "},
    )
    assert bad_w_patch.status_code == 422
    assert (await client.delete(f"/api/v1/wallets/{uuid4()}", headers=headers)).status_code == 404

    # Transaction edge cases
    transfer_via_txn = await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"wallet_id": w_inr["id"], "amount_minor": 1000, "type": "transfer"},
    )
    assert transfer_via_txn.status_code == 422

    missing_wallet_txn = await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={"wallet_id": str(uuid4()), "amount_minor": 1000, "type": "expense"},
    )
    assert missing_wallet_txn.status_code == 404

    txn = (
        await client.post(
            "/api/v1/transactions",
            headers=headers,
            json={
                "wallet_id": w_inr["id"],
                "amount_minor": 5000,
                "type": "expense",
                "category_id": parent_cat["id"],
                "occurred_at": datetime(2026, 12, 1, 12, 0, tzinfo=UTC).isoformat(),
            },
        )
    ).json()

    # Update transaction with clear_category and date range filter
    upd_txn = await client.patch(
        f"/api/v1/transactions/{txn['id']}",
        headers=headers,
        json={"clear_category": True, "description": "Cleared"},
    )
    assert upd_txn.status_code == 200
    assert upd_txn.json()["category_id"] is None

    filtered = await client.get(
        "/api/v1/transactions",
        headers=headers,
        params={
            "start_date": datetime(2026, 12, 1, 0, 0, tzinfo=UTC).isoformat(),
            "end_date": datetime(2026, 12, 2, 0, 0, tzinfo=UTC).isoformat(),
            "wallet_id": w_inr["id"],
        },
    )
    assert filtered.status_code == 200
    assert len(filtered.json()["items"]) == 1

    # Budget edge cases
    budget = (
        await client.post(
            "/api/v1/budgets",
            headers=headers,
            json={
                "category_id": parent_cat["id"],
                "month": "2026-12",
                "amount_minor": 10000,
            },
        )
    ).json()
    listed_budgets = await client.get("/api/v1/budgets?month=2026-12", headers=headers)
    assert listed_budgets.status_code == 200
    assert len(listed_budgets.json()) == 1
    assert listed_budgets.json()[0]["id"] == budget["id"]

    # Goal edge cases
    bad_goal = await client.post(
        "/api/v1/goals",
        headers=headers,
        json={"name": "   ", "target_amount_minor": 1000},
    )
    assert bad_goal.status_code == 422

    goal = (
        await client.post(
            "/api/v1/goals",
            headers=headers,
            json={"name": "Laptop", "target_amount_minor": 50000},
        )
    ).json()
    await client.patch(
        f"/api/v1/goals/{goal['id']}",
        headers=headers,
        json={"status": "cancelled"},
    )
    contrib_cancelled = await client.post(
        f"/api/v1/goals/{goal['id']}/contributions",
        headers=headers,
        json={"amount_minor": 1000},
    )
    assert contrib_cancelled.status_code == 422

    # Notification 404
    assert (
        await client.patch(f"/api/v1/notifications/{uuid4()}/read", headers=headers)
    ).status_code == 404

    # Analytics invalid type
    bad_breakdown = await client.get(
        "/api/v1/analytics/category-breakdown?type=transfer", headers=headers
    )
    assert bad_breakdown.status_code == 422
