from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.repositories.models import CategoryModel


async def _setup_user_wallet_and_categories(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    email: str,
) -> tuple[dict[str, str], str, dict[str, str]]:
    async with session_factory() as session:
        existing = (await session.execute(select(CategoryModel))).scalars().all()
        if not existing:
            for name in ("Food & Dining", "Groceries", "Transport", "Others"):
                session.add(CategoryModel(name=name, is_system=True, user_id=None))
            await session.commit()
            existing = (await session.execute(select(CategoryModel))).scalars().all()
        cats = {c.name: str(c.id) for c in existing}

    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Forecast User"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    w = await client.post(
        "/api/v1/wallets",
        json={
            "name": "Primary UPI",
            "type": "upi",
            "currency": "INR",
            "opening_balance_minor": 1_000_000,
        },
        headers=headers,
    )
    assert w.status_code == 201
    return headers, w.json()["id"], cats


@pytest.mark.asyncio
async def test_forecast_endpoint_serves_precomputed_snapshot_and_refreshes_on_write(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    """Inline mode (no Celery, as in tests): writes recompute the stored forecast; reads only
    read it. ADR-0015."""
    _, session_factory = test_app
    headers, wallet_id, cats = await _setup_user_wallet_and_categories(
        client, session_factory, "fc_user@example.in"
    )

    # Simulate 30 days (< 60 days -> cold start low_data_confidence=True)
    sim = await client.post(
        "/api/v1/demo/simulate",
        json={"days": 30, "persona": "salaried", "seed": 42, "wallet_id": wallet_id},
        headers=headers,
    )
    assert sim.status_code == 202

    res1 = await client.get("/api/v1/ml/forecast?horizon=15", headers=headers)
    assert res1.status_code == 200
    d1 = res1.json()
    assert d1["horizon"] == 15
    assert d1["status"] == "ready"
    assert d1["refresh_queued"] is False
    assert d1["low_data_confidence"] is True
    assert d1["data_sufficiency"] == "limited"
    assert d1["model_version"].startswith("lightgbm_quantile-p")
    assert d1["model_name"] == "lightgbm_quantile_cold_start"
    assert len(d1["input_hash"]) == 64
    assert d1["computed_at"]
    assert len(d1["daily"]) == 15
    assert len(d1["by_category"]) >= 1
    assert isinstance(d1["total_p10_minor"], int)
    assert d1["total_p10_minor"] <= d1["total_p50_minor"] <= d1["total_p90_minor"]
    assert d1["total_p50_minor"] == sum(d["p50_minor"] for d in d1["daily"])

    # Any horizon is a slice of the one stored run: same inputs, same computation.
    res_long = (await client.get("/api/v1/ml/forecast?horizon=45", headers=headers)).json()
    assert res_long["input_hash"] == d1["input_hash"]
    assert res_long["computed_at"] == d1["computed_at"]
    assert res_long["daily"][:15] == d1["daily"]

    # Second call: same inputs, served from the cache.
    res2 = await client.get("/api/v1/ml/forecast?horizon=15", headers=headers)
    assert res2.status_code == 200
    assert res2.json()["cached"] is True
    assert res2.json()["input_hash"] == d1["input_hash"]

    # A new transaction changes the inputs: the write recomputes, the read serves the new run.
    t_new = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_id,
            "amount_minor": 125_000,
            "type": "expense",
            "category_id": cats["Food & Dining"],
            "merchant_raw": "Swiggy",
        },
        headers=headers,
    )
    assert t_new.status_code == 201

    res3 = await client.get("/api/v1/ml/forecast?horizon=15", headers=headers)
    assert res3.status_code == 200
    d3 = res3.json()
    assert d3["status"] == "ready"
    assert d3["input_hash"] != d1["input_hash"]
    assert d3["computed_at"] >= d1["computed_at"]


@pytest.mark.asyncio
async def test_budget_risk_endpoint_and_user_isolation(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    headers_a, wallet_a, cats = await _setup_user_wallet_and_categories(
        client, session_factory, "fc_iso_a@example.in"
    )
    headers_b, _, _ = await _setup_user_wallet_and_categories(
        client, session_factory, "fc_iso_b@example.in"
    )

    now = datetime.now(UTC)
    month_str = f"{now.year:04d}-{now.month:02d}"

    # Create budget for User A
    b_res = await client.post(
        "/api/v1/budgets",
        json={
            "category_id": cats["Food & Dining"],
            "period": "monthly",
            "month": month_str,
            "amount_minor": 100_000,
            "rollover_enabled": False,
        },
        headers=headers_a,
    )
    assert b_res.status_code == 201

    # Add expense for User A
    t_res = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_a,
            "amount_minor": 90_000,
            "type": "expense",
            "category_id": cats["Food & Dining"],
            "merchant_raw": "Swiggy",
            "occurred_at": now.isoformat(),
        },
        headers=headers_a,
    )
    assert t_res.status_code == 201

    risk_a = await client.get("/api/v1/ml/budget-risk", headers=headers_a)
    assert risk_a.status_code == 200
    data_a = risk_a.json()
    assert data_a["month"] == month_str
    assert data_a["status"] == "ready"
    assert data_a["computed_at"]
    assert len(data_a["items"]) == 1
    item = data_a["items"][0]
    assert item["spent_so_far_minor"] == 90_000
    assert 0.0 <= item["exceed_probability"] <= 1.0
    assert item["risk_level"] in ("low", "medium", "high")

    # User B has zero budgets and cannot see User A's budget risk
    risk_b = await client.get("/api/v1/ml/budget-risk", headers=headers_b)
    assert risk_b.status_code == 200
    assert risk_b.json()["items"] == []
    assert risk_b.json()["input_hash"] != data_a["input_hash"]
