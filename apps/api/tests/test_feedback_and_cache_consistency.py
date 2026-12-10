"""Phase 9 API fixes found while wiring the web app.

- POST /insights/{id}/feedback is idempotent: repeating the latest answer writes nothing and does
  not lower the anomaly weight again.
- Budget writes invalidate the cached /ml/budget-risk result for that user only.
"""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.repositories.models import (
    CategoryModel,
    InsightFeedbackModel,
    InsightModel,
)


async def _register(client: AsyncClient, email: str) -> tuple[dict[str, str], UUID]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Phase Nine"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    return headers, UUID(me.json()["id"])


async def _categories(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, str]:
    async with session_factory() as session:
        existing = (await session.execute(select(CategoryModel))).scalars().all()
        if not existing:
            for name in ("Food & Dining", "Groceries", "Transport", "Shopping"):
                session.add(CategoryModel(name=name, is_system=True, user_id=None))
            await session.commit()
            existing = (await session.execute(select(CategoryModel))).scalars().all()
        return {c.name: str(c.id) for c in existing}


async def _feedback_rows(
    session_factory: async_sessionmaker[AsyncSession], insight_id: UUID
) -> int:
    async with session_factory() as session:
        stmt = select(func.count()).where(InsightFeedbackModel.insight_id == insight_id)
        return int((await session.execute(stmt)).scalar_one())


@pytest.mark.asyncio
async def test_insight_feedback_is_idempotent_and_scoped_to_owner(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    headers_a, user_a = await _register(client, "p9_insight_a@example.in")
    headers_b, _ = await _register(client, "p9_insight_b@example.in")

    async with session_factory() as session:
        insight = InsightModel(
            user_id=user_a,
            txn_id=None,
            type="anomaly_amount_spike",
            severity="medium",
            payload={"anomaly_type": "amount_spike", "reasons": ["3.1x your usual"]},
            status="open",
        )
        session.add(insight)
        await session.commit()
        insight_id = insight.id
    url = f"/api/v1/insights/{insight_id}/feedback"

    first = await client.post(url, json={"feedback": "not_useful"}, headers=headers_a)
    assert first.status_code == 200
    body1 = first.json()
    assert body1["created"] is True
    assert body1["insight"]["status"] == "not_useful"
    assert body1["updated_weight_multiplier"] == pytest.approx(0.8)

    # A double press / retry: same answer again.
    second = await client.post(url, json={"feedback": "not_useful"}, headers=headers_a)
    assert second.status_code == 200
    body2 = second.json()
    assert body2["created"] is False
    assert body2["feedback_id"] == body1["feedback_id"]
    assert body2["updated_weight_multiplier"] == pytest.approx(0.8)  # not lowered twice
    assert await _feedback_rows(session_factory, insight_id) == 1

    # Changing the answer is new feedback; "correct" does not lower the weight.
    third = await client.post(url, json={"feedback": "correct"}, headers=headers_a)
    assert third.status_code == 200
    assert third.json()["created"] is True
    assert third.json()["insight"]["status"] == "correct"
    assert third.json()["updated_weight_multiplier"] == pytest.approx(0.8)
    assert await _feedback_rows(session_factory, insight_id) == 2

    # Isolation: user B cannot answer (or learn about) user A's insight.
    other = await client.post(url, json={"feedback": "dismiss"}, headers=headers_b)
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "INSIGHT_NOT_FOUND"
    assert await _feedback_rows(session_factory, insight_id) == 2
    listed = await client.get("/api/v1/insights", headers=headers_a)
    assert [i["status"] for i in listed.json()] == ["correct"]


@pytest.mark.asyncio
async def test_budget_writes_invalidate_budget_risk_cache_per_user(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _categories(session_factory)
    headers_a, _ = await _register(client, "p9_budget_a@example.in")
    headers_b, _ = await _register(client, "p9_budget_b@example.in")
    now = datetime.now(UTC)
    month = f"{now.year:04d}-{now.month:02d}"

    async def create(headers: dict[str, str], category: str, amount_minor: int) -> str:
        res = await client.post(
            "/api/v1/budgets",
            json={"category_id": cats[category], "month": month, "amount_minor": amount_minor},
            headers=headers,
        )
        assert res.status_code == 201
        return str(res.json()["id"])

    async def risk(headers: dict[str, str]) -> dict[str, object]:
        res = await client.get(f"/api/v1/ml/budget-risk?month={month}", headers=headers)
        assert res.status_code == 200
        body: dict[str, object] = res.json()
        return body

    def limits(body: dict[str, object]) -> dict[str, int]:
        items = body["items"]
        assert isinstance(items, list)
        return {i["category_name"]: i["effective_budget_minor"] for i in items}

    await create(headers_a, "Food & Dining", 600_000)
    r1 = await risk(headers_a)
    assert r1["cached"] is False
    assert limits(r1) == {"Food & Dining": 600_000}
    assert (await risk(headers_a))["cached"] is True

    # Another user's budget write leaves A's cache alone and never leaks into A's view.
    await create(headers_b, "Groceries", 100_000)
    r_after_b = await risk(headers_a)
    assert r_after_b["cached"] is True
    assert limits(r_after_b) == {"Food & Dining": 600_000}
    assert limits(await risk(headers_b)) == {"Groceries": 100_000}

    # Create → the new budget shows immediately (previously: stale for up to the 1 h TTL).
    shopping = await create(headers_a, "Shopping", 300_000)
    r2 = await risk(headers_a)
    assert r2["cached"] is False
    assert limits(r2) == {"Food & Dining": 600_000, "Shopping": 300_000}

    # Update → the new limit shows immediately.
    assert (await risk(headers_a))["cached"] is True
    upd = await client.patch(
        f"/api/v1/budgets/{shopping}", json={"amount_minor": 450_000}, headers=headers_a
    )
    assert upd.status_code == 200
    r3 = await risk(headers_a)
    assert r3["cached"] is False
    assert limits(r3)["Shopping"] == 450_000

    # Delete → gone immediately.
    assert (await risk(headers_a))["cached"] is True
    dele = await client.delete(f"/api/v1/budgets/{shopping}", headers=headers_a)
    assert dele.status_code == 204
    r4 = await risk(headers_a)
    assert r4["cached"] is False
    assert limits(r4) == {"Food & Dining": 600_000}
