from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient


async def _setup_user_wallet_and_categories(
    client: AsyncClient, email: str
) -> tuple[dict[str, str], str, str, str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Password123!", "full_name": "Txn User"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    wallet = (
        await client.post(
            "/api/v1/wallets",
            headers=headers,
            json={"name": "Primary", "type": "bank", "opening_balance_minor": 500000},
        )
    ).json()

    cat_food = (
        await client.post("/api/v1/categories", headers=headers, json={"name": "Food"})
    ).json()
    cat_travel = (
        await client.post("/api/v1/categories", headers=headers, json={"name": "Travel"})
    ).json()
    return headers, wallet["id"], cat_food["id"], cat_travel["id"]


@pytest.mark.asyncio
async def test_transactions_filters_pagination_tags_and_splits(client: AsyncClient) -> None:
    headers, wallet_id, cat_food_id, cat_travel_id = await _setup_user_wallet_and_categories(
        client, "txn_user@example.in"
    )

    base_time = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

    # Create 3 transactions with tags and splits
    t1 = (
        await client.post(
            "/api/v1/transactions",
            headers=headers,
            json={
                "wallet_id": wallet_id,
                "amount_minor": 10000,
                "type": "expense",
                "category_id": cat_food_id,
                "merchant_raw": "Swiggy",
                "description": "Lunch order",
                "occurred_at": base_time.isoformat(),
                "tags": ["Food", "weekend", "food"],
            },
        )
    ).json()
    assert t1["tags"] == ["food", "weekend"]

    t2 = (
        await client.post(
            "/api/v1/transactions",
            headers=headers,
            json={
                "wallet_id": wallet_id,
                "amount_minor": 30000,
                "type": "expense",
                "description": "Trip combo",
                "occurred_at": (base_time + timedelta(hours=1)).isoformat(),
                "tags": ["travel"],
                "splits": [
                    {"category_id": cat_food_id, "amount_minor": 10000, "note": "Snacks"},
                    {"category_id": cat_travel_id, "amount_minor": 20000, "note": "Cab"},
                ],
            },
        )
    ).json()
    assert len(t2["splits"]) == 2

    t3 = (
        await client.post(
            "/api/v1/transactions",
            headers=headers,
            json={
                "wallet_id": wallet_id,
                "amount_minor": 100000,
                "type": "income",
                "description": "Freelance payout",
                "occurred_at": (base_time + timedelta(hours=2)).isoformat(),
                "tags": ["income"],
            },
        )
    ).json()

    # Invalid split sum fails
    bad_split = await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": wallet_id,
            "amount_minor": 5000,
            "type": "expense",
            "splits": [{"category_id": cat_food_id, "amount_minor": 4000}],
        },
    )
    assert bad_split.status_code == 422
    assert bad_split.json()["error"]["code"] == "TRANSACTION_SPLIT_SUM_MISMATCH"

    # Cursor pagination (limit=2)
    page1 = (await client.get("/api/v1/transactions?limit=2", headers=headers)).json()
    assert len(page1["items"]) == 2
    assert page1["has_more"] is True
    assert page1["items"][0]["id"] == t3["id"]
    assert page1["items"][1]["id"] == t2["id"]

    page2 = (
        await client.get(
            f"/api/v1/transactions?limit=2&cursor={page1['next_cursor']}",
            headers=headers,
        )
    ).json()
    assert len(page2["items"]) == 1
    assert page2["has_more"] is False
    assert page2["items"][0]["id"] == t1["id"]

    # Invalid cursor returns 422
    bad_cursor = await client.get("/api/v1/transactions?cursor=not-a-cursor", headers=headers)
    assert bad_cursor.status_code == 422

    # Filter by tag
    by_tag = (await client.get("/api/v1/transactions?tag=weekend", headers=headers)).json()
    assert [item["id"] for item in by_tag["items"]] == [t1["id"]]

    # Filter by search
    by_search = (await client.get("/api/v1/transactions?search=swiggy", headers=headers)).json()
    assert [item["id"] for item in by_search["items"]] == [t1["id"]]

    # Filter by amount range & type
    by_amt = (
        await client.get(
            "/api/v1/transactions?type=expense&min_amount_minor=15000&max_amount_minor=40000",
            headers=headers,
        )
    ).json()
    assert [item["id"] for item in by_amt["items"]] == [t2["id"]]

    # Filter by split category
    by_split_cat = (
        await client.get(
            f"/api/v1/transactions?category_id={cat_travel_id}",
            headers=headers,
        )
    ).json()
    assert [item["id"] for item in by_split_cat["items"]] == [t2["id"]]

    # Update transaction
    upd = await client.patch(
        f"/api/v1/transactions/{t1['id']}",
        headers=headers,
        json={"amount_minor": 15000, "tags": ["updated"]},
    )
    assert upd.status_code == 200
    assert upd.json()["amount_minor"] == 15000
    assert upd.json()["tags"] == ["updated"]

    # Delete transaction
    del_res = await client.delete(f"/api/v1/transactions/{t1['id']}", headers=headers)
    assert del_res.status_code == 204
