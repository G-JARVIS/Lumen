from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings
from lumen_api.repositories.models import CategoryModel
from lumen_api.services.factories import build_insight_service


async def _setup_user(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    email: str,
) -> tuple[dict[str, str], str, str, dict[str, str]]:
    async with session_factory() as session:
        existing = (await session.execute(select(CategoryModel))).scalars().all()
        if not existing:
            for name in ("Food & Dining", "Entertainment", "Shopping", "Others"):
                session.add(CategoryModel(name=name, is_system=True, user_id=None))
            await session.commit()
            existing = (await session.execute(select(CategoryModel))).scalars().all()
        cats = {c.name: str(c.id) for c in existing}

    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Insight User"},
    )
    assert reg.status_code == 201
    user_id = reg.json()["user"]["id"]
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    w = await client.post(
        "/api/v1/wallets",
        json={
            "name": "Primary UPI",
            "type": "upi",
            "currency": "INR",
            "opening_balance_minor": 5_000_000,
        },
        headers=headers,
    )
    assert w.status_code == 201
    return headers, user_id, w.json()["id"], cats


@pytest.mark.asyncio
async def test_duplicate_insight_idempotency_daily_cap_and_feedback(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    headers, user_id, wallet_id, cats = await _setup_user(
        client, session_factory, "ins_dup@example.in"
    )

    now = datetime.now(UTC)
    # Create first Swiggy transaction
    t1 = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_id,
            "amount_minor": 65_000,
            "type": "expense",
            "category_id": cats["Food & Dining"],
            "merchant_raw": "Swiggy",
            "occurred_at": (now - timedelta(minutes=20)).isoformat(),
        },
        headers=headers,
    )
    assert t1.status_code == 201

    # Create duplicate Swiggy transaction within window -> triggers insight
    t2 = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_id,
            "amount_minor": 65_000,
            "type": "expense",
            "category_id": cats["Food & Dining"],
            "merchant_raw": "Swiggy",
            "occurred_at": now.isoformat(),
        },
        headers=headers,
    )
    assert t2.status_code == 201
    t2_id = t2.json()["id"]

    # Re-running analyze_transaction is idempotent (no duplicate insight)
    async with session_factory() as session:
        svc = build_insight_service(session, Settings())
        dup_again = await svc.analyze_transaction(user_id=UUID(user_id), transaction_id=UUID(t2_id))
        assert dup_again is None

    ins_res = await client.get("/api/v1/insights?type=anomaly_duplicate_charge", headers=headers)
    assert ins_res.status_code == 200
    insights = ins_res.json()
    assert len(insights) == 1
    ins_id = insights[0]["id"]
    assert insights[0]["payload"]["config_version"] == "1.0"
    assert len(insights[0]["payload"]["reasons"]) >= 1
    assert insights[0]["payload"]["reasons"][0].startswith("Possible duplicate: ₹650 at swiggy")

    # Dismiss feedback down-weights that anomaly type
    fb_res = await client.post(
        f"/api/v1/insights/{ins_id}/feedback",
        json={"feedback": "dismiss"},
        headers=headers,
    )
    assert fb_res.status_code == 200
    assert fb_res.json()["insight"]["status"] == "dismissed"
    assert fb_res.json()["updated_weight_multiplier"] < 1.0

    # Daily alert cap (default 2) blocks a 3rd alert on the same day
    for idx in range(2):
        await client.post(
            "/api/v1/transactions",
            json={
                "wallet_id": wallet_id,
                "amount_minor": 33_000 + idx * 100,
                "type": "expense",
                "category_id": cats["Shopping"],
                "merchant_raw": f"Zara{idx}",
                "occurred_at": (now + timedelta(minutes=idx + 1)).isoformat(),
            },
            headers=headers,
        )
        await client.post(
            "/api/v1/transactions",
            json={
                "wallet_id": wallet_id,
                "amount_minor": 33_000 + idx * 100,
                "type": "expense",
                "category_id": cats["Shopping"],
                "merchant_raw": f"Zara{idx}",
                "occurred_at": (now + timedelta(minutes=idx + 2)).isoformat(),
            },
            headers=headers,
        )

    all_ins = await client.get("/api/v1/insights", headers=headers)
    assert len(all_ins.json()) <= 2


@pytest.mark.asyncio
async def test_recurring_confirm_reject_and_user_isolation(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    headers_a, _uid_a, wallet_a, cats = await _setup_user(
        client, session_factory, "rec_iso_a@example.in"
    )
    headers_b, _uid_b, _wallet_b, _ = await _setup_user(
        client, session_factory, "rec_iso_b@example.in"
    )

    # Create 4 monthly Netflix transactions for User A
    for m in range(1, 5):
        res = await client.post(
            "/api/v1/transactions",
            json={
                "wallet_id": wallet_a,
                "amount_minor": 64_900,
                "type": "expense",
                "category_id": cats["Entertainment"],
                "merchant_raw": "NETFLIX.COM",
                "occurred_at": datetime(2026, m, 5, 10, 0, tzinfo=UTC).isoformat(),
            },
            headers=headers_a,
        )
        assert res.status_code == 201

    rec_a = await client.get("/api/v1/recurring/detected", headers=headers_a)
    assert rec_a.status_code == 200
    items_a = rec_a.json()
    assert len(items_a) == 1
    assert items_a[0]["merchant_norm"] == "netflix"
    cand_id = items_a[0]["id"]

    # User B cannot see or reject User A's recurring candidate
    rec_b = await client.get("/api/v1/recurring/detected", headers=headers_b)
    assert rec_b.status_code == 200
    assert rec_b.json() == []

    rej_b = await client.post(f"/api/v1/recurring/{cand_id}/reject", headers=headers_b)
    assert rej_b.status_code == 404

    # User A rejects candidate -> stays rejected and is not re-suggested on next Netflix txn
    rej_a = await client.post(f"/api/v1/recurring/{cand_id}/reject", headers=headers_a)
    assert rej_a.status_code == 200
    assert rej_a.json()["status"] == "rejected"

    await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_a,
            "amount_minor": 64_900,
            "type": "expense",
            "category_id": cats["Entertainment"],
            "merchant_raw": "NETFLIX INDIA",
            "occurred_at": datetime(2026, 5, 5, 10, 0, tzinfo=UTC).isoformat(),
        },
        headers=headers_a,
    )
    rec_a_after = await client.get("/api/v1/recurring/detected", headers=headers_a)
    assert rec_a_after.json()[0]["status"] == "rejected"
