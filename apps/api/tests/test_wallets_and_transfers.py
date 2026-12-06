import pytest
from httpx import AsyncClient


async def _register_and_headers(client: AsyncClient, email: str) -> dict[str, str]:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Password123!", "full_name": "Test User"},
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_wallets_crud_balance_and_credit_card_utilization(client: AsyncClient) -> None:
    headers = await _register_and_headers(client, "wallet_user@example.in")

    # Create bank wallet
    bank_res = await client.post(
        "/api/v1/wallets",
        headers=headers,
        json={
            "name": "HDFC Savings",
            "type": "bank",
            "currency": "INR",
            "opening_balance_minor": 100000,
        },
    )
    assert bank_res.status_code == 201
    bank = bank_res.json()
    assert bank["balance_minor"] == 100000
    assert bank["credit_utilization_percent"] is None

    # Create credit card wallet with limit 50,000 paise
    cc_res = await client.post(
        "/api/v1/wallets",
        headers=headers,
        json={
            "name": "HDFC Millennia",
            "type": "credit_card",
            "currency": "INR",
            "opening_balance_minor": 0,
            "credit_limit_minor": 50000,
        },
    )
    assert cc_res.status_code == 201
    cc = cc_res.json()
    assert cc["balance_minor"] == 0
    assert cc["credit_utilization_percent"] == 0.0
    assert cc["available_credit_minor"] == 50000

    # Record expense on credit card (12,500 paise -> 25% utilization)
    txn_res = await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": cc["id"],
            "amount_minor": 12500,
            "type": "expense",
            "description": "Dinner",
        },
    )
    assert txn_res.status_code == 201

    cc_get = await client.get(f"/api/v1/wallets/{cc['id']}", headers=headers)
    assert cc_get.status_code == 200
    cc_data = cc_get.json()
    assert cc_data["balance_minor"] == -12500
    assert cc_data["credit_utilization_percent"] == 25.0
    assert cc_data["available_credit_minor"] == 37500

    # Update wallet
    patch_res = await client.patch(
        f"/api/v1/wallets/{bank['id']}",
        headers=headers,
        json={"name": "HDFC Primary", "is_archived": True},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == "HDFC Primary"
    assert patch_res.json()["is_archived"] is True

    # Delete wallet
    del_res = await client.delete(f"/api/v1/wallets/{bank['id']}", headers=headers)
    assert del_res.status_code == 204
    get_deleted = await client.get(f"/api/v1/wallets/{bank['id']}", headers=headers)
    assert get_deleted.status_code == 404


@pytest.mark.asyncio
async def test_transfer_preview_and_atomic_execution(client: AsyncClient) -> None:
    headers = await _register_and_headers(client, "transfer_user@example.in")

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
            json={"name": "Cash", "type": "cash", "opening_balance_minor": 5000},
        )
    ).json()

    # Preview transfer (non-mutating)
    preview_res = await client.post(
        f"/api/v1/wallets/{w1['id']}/transfer/preview",
        headers=headers,
        json={"to_wallet_id": w2["id"], "amount_minor": 20000},
    )
    assert preview_res.status_code == 200
    preview = preview_res.json()
    assert preview["from_balance_before_minor"] == 100000
    assert preview["from_balance_after_minor"] == 80000
    assert preview["to_balance_before_minor"] == 5000
    assert preview["to_balance_after_minor"] == 25000

    # Verify balances unchanged after preview
    assert (await client.get(f"/api/v1/wallets/{w1['id']}", headers=headers)).json()[
        "balance_minor"
    ] == 100000

    # Execute transfer
    exec_res = await client.post(
        f"/api/v1/wallets/{w1['id']}/transfer",
        headers=headers,
        json={"to_wallet_id": w2["id"], "amount_minor": 20000, "description": "ATM withdrawal"},
    )
    assert exec_res.status_code == 201
    transfer = exec_res.json()
    assert transfer["from_balance_after_minor"] == 80000
    assert transfer["to_balance_after_minor"] == 25000
    outflow = transfer["outflow_transaction"]
    inflow = transfer["inflow_transaction"]
    assert outflow["transfer_group_id"] == transfer["transfer_group_id"]
    assert inflow["transfer_group_id"] == transfer["transfer_group_id"]
    assert outflow["direction"] == "outflow"
    assert inflow["direction"] == "inflow"

    # Same-wallet transfer fails
    same_res = await client.post(
        f"/api/v1/wallets/{w1['id']}/transfer",
        headers=headers,
        json={"to_wallet_id": w1["id"], "amount_minor": 1000},
    )
    assert same_res.status_code == 422
    assert same_res.json()["error"]["code"] == "TRANSFER_SAME_WALLET"

    # Deleting one leg deletes both legs and restores balances
    del_leg = await client.delete(
        f"/api/v1/transactions/{outflow['id']}",
        headers=headers,
    )
    assert del_leg.status_code == 204
    assert (await client.get(f"/api/v1/wallets/{w1['id']}", headers=headers)).json()[
        "balance_minor"
    ] == 100000
    assert (await client.get(f"/api/v1/wallets/{w2['id']}", headers=headers)).json()[
        "balance_minor"
    ] == 5000
    assert (
        await client.get(f"/api/v1/transactions/{inflow['id']}", headers=headers)
    ).status_code == 404
