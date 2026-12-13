"""Overdrafts, credit cards as liabilities, net worth, balance history, and user isolation."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient

from lumen_api.domain.entities import WalletType
from lumen_api.domain.wallet_rules import (
    assets_and_liabilities,
    overdraft_blocked,
    shortfall_minor,
    wallet_position,
)

Headers = dict[str, str]


async def _register(client: AsyncClient, email: str) -> Headers:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Person"},
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def _wallet(client: AsyncClient, headers: Headers, **body: object) -> dict[str, Any]:
    res = await client.post("/api/v1/wallets", json=body, headers=headers)
    assert res.status_code == 201, res.text
    created: dict[str, Any] = res.json()
    return created


async def _get(client: AsyncClient, headers: Headers, wallet_id: str) -> dict[str, Any]:
    body: dict[str, Any] = (
        await client.get(f"/api/v1/wallets/{wallet_id}", headers=headers)
    ).json()
    return body


def _txn(wallet: dict[str, Any], amount: int, kind: str = "expense", **extra: object) -> Any:
    return {"wallet_id": wallet["id"], "amount_minor": amount, "type": kind, **extra}


# --- Pure rules ---


def test_a_negative_bank_balance_is_overdrawn_and_a_card_balance_is_outstanding() -> None:
    bank = wallet_position(WalletType.BANK, -5_000, None)
    assert bank.is_overdrawn and bank.available_minor == 0 and bank.outstanding_minor == 0
    card = wallet_position(WalletType.CREDIT_CARD, -40_000, 50_000)
    assert not card.is_overdrawn
    assert (card.outstanding_minor, card.available_minor, card.over_limit_minor) == (
        40_000,
        10_000,
        0,
    )
    assert card.utilization_percent == 80.0


def test_a_card_over_its_limit_reports_the_excess_not_negative_credit() -> None:
    card = wallet_position(WalletType.CREDIT_CARD, -15_063_933, 15_000_000)
    assert card.over_limit_minor == 63_933
    assert card.available_minor == 0
    assert card.utilization_percent == 100.43


def test_a_card_in_credit_or_without_a_limit() -> None:
    assert wallet_position(WalletType.CREDIT_CARD, 2_000, 50_000).available_minor == 52_000
    no_limit = wallet_position(WalletType.CREDIT_CARD, -9_000, None)
    assert no_limit.available_minor is None and no_limit.outstanding_minor == 9_000
    assert shortfall_minor(no_limit.available_minor, 10**9) == 0


@pytest.mark.parametrize(
    ("kind", "limit", "before", "after", "blocked"),
    [
        (WalletType.BANK, None, 100, 0, False),
        (WalletType.BANK, None, 100, -1, True),
        (WalletType.BANK, None, -500, -400, False),  # improving is always allowed
        (WalletType.BANK, None, -500, -600, True),
        (WalletType.CREDIT_CARD, 1_000, -900, -1_000, False),
        (WalletType.CREDIT_CARD, 1_000, -900, -1_001, True),
        (WalletType.CREDIT_CARD, None, 0, -(10**9), False),
    ],
)
def test_no_overdraft_floor(
    kind: WalletType, limit: int | None, before: int, after: int, blocked: bool
) -> None:
    def check(allow: bool) -> bool:
        return overdraft_blocked(
            allow_overdraft=allow,
            wallet_type=kind,
            credit_limit_minor=limit,
            balance_before_minor=before,
            balance_after_minor=after,
        )

    assert check(False) is blocked
    assert check(True) is False


def test_net_worth_is_assets_minus_liabilities() -> None:
    assert assets_and_liabilities([100, -30, 0, 50, -5]) == (150, 35)


# --- Through the API ---


async def test_summary_splits_net_worth_and_leaves_archived_wallets_out(
    client: AsyncClient,
) -> None:
    headers = await _register(client, "worth@example.in")
    bank = await _wallet(client, headers, name="Bank", type="bank", opening_balance_minor=500_000)
    card = await _wallet(
        client, headers, name="Card", type="credit_card", credit_limit_minor=100_000
    )
    await _wallet(client, headers, name="Old", type="cash", opening_balance_minor=7_000)
    old_id = (await client.get("/api/v1/wallets", headers=headers)).json()[-1]["id"]
    await client.post("/api/v1/transactions", json=_txn(card, 30_000), headers=headers)
    await client.post("/api/v1/transactions", json=_txn(bank, 550_000), headers=headers)

    s = (await client.get("/api/v1/analytics/summary", headers=headers)).json()
    assert (s["assets_minor"], s["liabilities_minor"], s["net_worth_minor"]) == (
        7_000,
        80_000,  # 30,000 on the card and a bank account 50,000 below zero
        -73_000,
    )
    await client.patch(f"/api/v1/wallets/{old_id}", json={"is_archived": True}, headers=headers)
    s = (await client.get("/api/v1/analytics/summary", headers=headers)).json()
    assert (s["assets_minor"], s["net_worth_minor"]) == (0, -80_000)


async def test_overdrawing_is_allowed_by_default_and_refused_on_a_no_overdraft_wallet(
    client: AsyncClient,
) -> None:
    headers = await _register(client, "overdraft@example.in")
    soft = await _wallet(client, headers, name="UPI", type="upi", opening_balance_minor=10_000)
    hard = await _wallet(
        client,
        headers,
        name="Cash",
        type="cash",
        opening_balance_minor=10_000,
        allow_overdraft=False,
    )
    assert soft["allow_overdraft"] is True and hard["allow_overdraft"] is False

    ok = await client.post("/api/v1/transactions", json=_txn(soft, 10_001), headers=headers)
    assert ok.status_code == 201
    assert (await _get(client, headers, soft["id"]))["is_overdrawn"] is True

    refused = await client.post("/api/v1/transactions", json=_txn(hard, 10_001), headers=headers)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "WALLET_OVERDRAFT_BLOCKED"
    assert (await _get(client, headers, hard["id"]))["balance_minor"] == 10_000

    # Exactly the balance is fine; raising that expense later is not, lowering it is.
    exact = await client.post("/api/v1/transactions", json=_txn(hard, 10_000), headers=headers)
    assert exact.status_code == 201
    url = f"/api/v1/transactions/{exact.json()['id']}"
    raised = await client.patch(url, json={"amount_minor": 10_001}, headers=headers)
    assert raised.json()["error"]["code"] == "WALLET_OVERDRAFT_BLOCKED"
    lowered = await client.patch(url, json={"amount_minor": 9_000}, headers=headers)
    assert lowered.status_code == 200

    # Moving an expense into the wallet counts too.
    other = await client.post("/api/v1/transactions", json=_txn(soft, 5_000), headers=headers)
    moved = await client.patch(
        f"/api/v1/transactions/{other.json()['id']}",
        json={"wallet_id": hard["id"]},
        headers=headers,
    )
    assert moved.json()["error"]["code"] == "WALLET_OVERDRAFT_BLOCKED"


async def test_transfer_preview_warns_and_a_transfer_keeps_net_worth(client: AsyncClient) -> None:
    headers = await _register(client, "transfer_rules@example.in")
    bank = await _wallet(client, headers, name="Bank", type="bank", opening_balance_minor=50_000)
    cash = await _wallet(client, headers, name="Cash", type="cash")
    url = f"/api/v1/wallets/{bank['id']}/transfer"
    body = {"to_wallet_id": cash["id"], "amount_minor": 60_000}

    preview = (await client.post(f"{url}/preview", json=body, headers=headers)).json()
    assert (preview["shortfall_minor"], preview["blocked"]) == (10_000, False)
    done = await client.post(url, json=body, headers=headers)
    assert done.status_code == 201, done.text
    assert done.json()["net_worth_before_minor"] == 50_000
    assert done.json()["net_worth_after_minor"] == 50_000
    assert (await _get(client, headers, bank["id"]))["is_overdrawn"] is True

    # The same on a wallet set to no-overdraft: the preview says so and the transfer is refused.
    await client.patch(
        f"/api/v1/wallets/{cash['id']}", json={"allow_overdraft": False}, headers=headers
    )
    back = {"to_wallet_id": bank["id"], "amount_minor": 60_001}
    url = f"/api/v1/wallets/{cash['id']}/transfer"
    preview = (await client.post(f"{url}/preview", json=back, headers=headers)).json()
    assert (preview["shortfall_minor"], preview["blocked"]) == (1, True)
    refused = await client.post(url, json=back, headers=headers)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "WALLET_OVERDRAFT_BLOCKED"


async def test_paying_the_card_reduces_the_liability_not_net_worth(client: AsyncClient) -> None:
    headers = await _register(client, "card@example.in")
    bank = await _wallet(client, headers, name="Bank", type="bank", opening_balance_minor=90_000)
    card = await _wallet(
        client,
        headers,
        name="Card",
        type="credit_card",
        credit_limit_minor=50_000,
        opening_balance_minor=-60_000,
        account_last4="7730",
    )
    assert card["over_limit_minor"] == 10_000 and card["account_last4"] == "7730"
    res = await client.post(
        f"/api/v1/wallets/{bank['id']}/transfer",
        json={"to_wallet_id": card["id"], "amount_minor": 60_000},
        headers=headers,
    )
    assert res.json()["net_worth_before_minor"] == res.json()["net_worth_after_minor"] == 30_000
    s = (await client.get("/api/v1/analytics/summary", headers=headers)).json()
    assert (s["assets_minor"], s["liabilities_minor"]) == (30_000, 0)


async def test_archived_wallets_take_no_transfers(client: AsyncClient) -> None:
    headers = await _register(client, "archived@example.in")
    a = await _wallet(client, headers, name="A", type="bank", opening_balance_minor=10_000)
    b = await _wallet(client, headers, name="B", type="cash")
    await client.patch(f"/api/v1/wallets/{b['id']}", json={"is_archived": True}, headers=headers)
    res = await client.post(
        f"/api/v1/wallets/{a['id']}/transfer",
        json={"to_wallet_id": b["id"], "amount_minor": 100},
        headers=headers,
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "TRANSFER_WALLET_ARCHIVED"


async def test_balance_history_ends_at_the_balance_and_month_flows_include_transfers(
    client: AsyncClient,
) -> None:
    headers = await _register(client, "history@example.in")
    bank = await _wallet(client, headers, name="Bank", type="bank", opening_balance_minor=100_000)
    cash = await _wallet(client, headers, name="Cash", type="cash")
    now = datetime.now(UTC)
    three_days_ago = (now - timedelta(days=3)).isoformat()
    long_ago = (now - timedelta(days=60)).isoformat()
    for body in (
        _txn(bank, 10_000, occurred_at=long_ago),
        _txn(bank, 5_000, occurred_at=three_days_ago),
        _txn(bank, 2_000, "income"),
    ):
        res = await client.post("/api/v1/transactions", json=body, headers=headers)
        assert res.status_code == 201
    await client.post(
        f"/api/v1/wallets/{bank['id']}/transfer",
        json={"to_wallet_id": cash["id"], "amount_minor": 7_000},
        headers=headers,
    )

    res = await client.get(f"/api/v1/wallets/{bank['id']}/balance-history?days=7", headers=headers)
    points = res.json()["points"]
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    assert [p["day"] for p in points] == [
        (today - timedelta(days=6 - i)).isoformat() for i in range(7)
    ]
    assert [p["balance_minor"] for p in points] == [90_000] * 3 + [85_000] * 3 + [80_000]

    wallet = await _get(client, headers, bank["id"])
    assert wallet["balance_minor"] == points[-1]["balance_minor"]
    spent_this_month = 5_000 if date.fromisoformat(points[3]["day"]).month == today.month else 0
    assert wallet["month_in_minor"] == 2_000
    assert wallet["month_out_minor"] == 7_000 + spent_this_month

    every = (await client.get("/api/v1/wallets/balance-history?days=7", headers=headers)).json()
    assert {h["wallet_id"] for h in every} == {bank["id"], cash["id"]}
    bad = await client.get("/api/v1/wallets/balance-history?days=1", headers=headers)
    assert bad.status_code == 422


async def test_wallet_settings_validate_and_clear(client: AsyncClient) -> None:
    headers = await _register(client, "settings@example.in")
    for bad in ({"account_last4": "12"}, {"account_last4": "12a4"}, {"name": "   "}):
        body = {"name": "W", "type": "bank", **bad}
        res = await client.post("/api/v1/wallets", json=body, headers=headers)
        assert res.status_code == 422, bad
    w = await _wallet(client, headers, name="W", type="bank", account_last4="1234")
    url = f"/api/v1/wallets/{w['id']}"
    kept = await client.patch(url, json={"name": "Renamed"}, headers=headers)
    assert kept.json()["account_last4"] == "1234"
    cleared = await client.patch(url, json={"account_last4": ""}, headers=headers)
    assert cleared.json()["account_last4"] is None


async def test_user_b_cannot_read_or_move_user_a_wallets(client: AsyncClient) -> None:
    a = await _register(client, "iso_a@example.in")
    b = await _register(client, "iso_b@example.in")
    wallet_a = await _wallet(client, a, name="A", type="bank", opening_balance_minor=10_000)
    wallet_b = await _wallet(client, b, name="B", type="bank", opening_balance_minor=10_000)
    url = f"/api/v1/wallets/{wallet_a['id']}"

    assert (await client.get(f"{url}/balance-history", headers=b)).status_code == 404
    assert (await client.get(f"{url}/balance-history")).status_code == 401
    every = (await client.get("/api/v1/wallets/balance-history", headers=b)).json()
    assert [h["wallet_id"] for h in every] == [wallet_b["id"]]
    patch = await client.patch(
        url, json={"allow_overdraft": False, "account_last4": "9999"}, headers=b
    )
    assert patch.status_code == 404

    out_of_a = {"to_wallet_id": wallet_b["id"], "amount_minor": 100}
    into_a = {"to_wallet_id": wallet_a["id"], "amount_minor": 100}
    for path in ("transfer", "transfer/preview"):
        res = await client.post(f"{url}/{path}", json=out_of_a, headers=b)
        assert res.status_code == 404
        res = await client.post(f"/api/v1/wallets/{wallet_b['id']}/{path}", json=into_a, headers=b)
        assert res.status_code == 404

    untouched = await _get(client, a, wallet_a["id"])
    assert (untouched["balance_minor"], untouched["allow_overdraft"]) == (10_000, True)
    assert untouched["account_last4"] is None
    worth_b = (await client.get("/api/v1/analytics/summary", headers=b)).json()
    assert worth_b["net_worth_minor"] == 10_000
