"""Demo data through the real ingestion path: linked transfers, funded wallets, both personas."""

from collections import defaultdict
from typing import Any

import pytest
from httpx import AsyncClient

SIM = {"days": 90, "seed": 42, "start_date": "2026-06-01"}


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Person"},
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def _simulate(
    client: AsyncClient, headers: dict[str, str], **overrides: object
) -> dict[str, Any]:
    res = await client.post("/api/v1/demo/simulate", json={**SIM, **overrides}, headers=headers)
    assert res.status_code == 202, res.text
    body: dict[str, Any] = res.json()
    return body


async def _wallets(client: AsyncClient, headers: dict[str, str]) -> dict[str, dict[str, Any]]:
    res = await client.get("/api/v1/wallets", headers=headers)
    return {w["type"]: w for w in res.json()}


async def _all_transfers(client: AsyncClient, headers: dict[str, str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        params: dict[str, str] = {"type": "transfer", "limit": "100"}
        if cursor:
            params["cursor"] = cursor
        page = (await client.get("/api/v1/transactions", params=params, headers=headers)).json()
        rows += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return rows


async def test_default_persona_keeps_every_wallet_funded(client: AsyncClient) -> None:
    headers = await _register(client, "balanced@example.in")
    await _simulate(client, headers)
    wallets = await _wallets(client, headers)
    assert {t: w["is_overdrawn"] for t, w in wallets.items()} == dict.fromkeys(wallets, False)
    assert min(wallets[t]["balance_minor"] for t in ("bank", "upi", "cash")) >= 0

    history = (await client.get("/api/v1/wallets/balance-history?days=366", headers=headers)).json()
    by_id = {h["wallet_id"]: h["points"] for h in history}
    for kind in ("bank", "upi", "cash"):
        assert min(p["balance_minor"] for p in by_id[wallets[kind]["id"]]) >= 0, kind

    card = wallets["credit_card"]
    assert card["outstanding_minor"] == -card["balance_minor"] > 0
    assert card["over_limit_minor"] == 0


async def test_stretched_persona_shows_an_overdrawn_wallet(client: AsyncClient) -> None:
    headers = await _register(client, "stretched@example.in")
    await _simulate(client, headers, persona="stretched")
    wallets = await _wallets(client, headers)
    assert wallets["upi"]["is_overdrawn"] is True
    assert wallets["upi"]["available_minor"] == 0
    assert wallets["credit_card"]["is_overdrawn"] is False  # a card is never "overdrawn"


async def test_simulated_transfers_are_linked_pairs_that_net_to_zero(client: AsyncClient) -> None:
    headers = await _register(client, "pairs@example.in")
    await _simulate(client, headers)
    groups: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in await _all_transfers(client, headers):
        groups[t["transfer_group_id"]].append(t)
    assert groups and None not in groups
    for legs in groups.values():
        assert sorted(t["direction"] for t in legs) == ["inflow", "outflow"]
        assert legs[0]["amount_minor"] == legs[1]["amount_minor"]
        assert legs[0]["wallet_id"] != legs[1]["wallet_id"]
        assert legs[0]["occurred_at"] == legs[1]["occurred_at"]

    # Net worth moves by income minus spending only: transfers add nothing.
    summary = (await client.get("/api/v1/analytics/summary", headers=headers)).json()
    opening = sum(w["opening_balance_minor"] for w in (await _wallets(client, headers)).values())
    assert summary["net_worth_minor"] == opening + summary["net_savings_minor"]


async def test_a_second_run_adds_neither_rows_nor_single_legs(client: AsyncClient) -> None:
    headers = await _register(client, "again@example.in")
    first = await _simulate(client, headers, days=30)
    again = await _simulate(client, headers, days=30)
    assert first["imported_rows"] > 0
    assert again["imported_rows"] == 0


async def test_one_wallet_gets_no_transfers_to_itself(client: AsyncClient) -> None:
    headers = await _register(client, "single@example.in")
    wallet = await client.post(
        "/api/v1/wallets", json={"name": "Only bank", "type": "bank"}, headers=headers
    )
    await _simulate(client, headers, days=30, wallet_id=wallet.json()["id"])
    assert await _all_transfers(client, headers) == []
    # Also without naming it: every wallet hint falls back to the only wallet.
    await _simulate(client, headers, days=30, seed=43)
    assert await _all_transfers(client, headers) == []


@pytest.mark.parametrize("persona", ["student", "salaried", "freelancer"])
async def test_evaluation_personas_can_still_be_simulated(
    client: AsyncClient, persona: str
) -> None:
    headers = await _register(client, f"{persona}@example.in")
    body = await _simulate(client, headers, days=20, persona=persona)
    assert body["imported_rows"] > 0
