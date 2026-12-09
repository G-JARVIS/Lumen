"""Phase 9 / Stage 4C: category feedback is idempotent and can be undone."""

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.repositories.ml_repo import SqlAlchemyMlRepository
from lumen_api.repositories.models import (
    MlFeedbackModel,
    UserMerchantOverrideModel,
    UserSeenMerchantModel,
)
from tests.test_ml_pipeline import _register_and_create_wallet, _seed_categories_and_get_map

MERCHANT = "Nebula Mystery Store"


async def _expense(client: AsyncClient, headers: dict[str, str], wallet: str) -> dict[str, object]:
    res = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet,
            "amount_minor": 25_000,
            "type": "expense",
            "merchant_raw": MERCHANT,
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    out: dict[str, object] = res.json()
    return out


async def _get_txn(
    client: AsyncClient, headers: dict[str, str], txn_id: object
) -> dict[str, object]:
    res = await client.get(f"/api/v1/transactions/{txn_id}", headers=headers)
    assert res.status_code == 200, res.text
    out: dict[str, object] = res.json()
    return out


async def _feedback(
    client: AsyncClient, headers: dict[str, str], txn_id: object, category_id: UUID
) -> tuple[int, dict[str, object]]:
    res = await client.post(
        "/api/v1/ml/feedback",
        json={"transaction_id": str(txn_id), "category_id": str(category_id)},
        headers=headers,
    )
    body: dict[str, object] = res.json()
    return res.status_code, body


async def _merchant_state(
    session_factory: async_sessionmaker[AsyncSession], user_id: str
) -> tuple[str | None, bool]:
    """(override category name or None, merchant seen?) for MERCHANT's normalised form."""
    async with session_factory() as s:
        override = (
            await s.execute(
                select(UserMerchantOverrideModel.category_name).where(
                    UserMerchantOverrideModel.user_id == UUID(user_id)
                )
            )
        ).scalar_one_or_none()
        seen = (
            await s.execute(
                select(func.count())
                .select_from(UserSeenMerchantModel)
                .where(UserSeenMerchantModel.user_id == UUID(user_id))
            )
        ).scalar_one()
    return override, seen > 0


async def _seen_before(session_factory: async_sessionmaker[AsyncSession], user_id: str) -> bool:
    return (await _merchant_state(session_factory, user_id))[1]


@pytest.mark.asyncio
async def test_feedback_double_submit_is_idempotent(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers, wallet = await _register_and_create_wallet(client, "fb_idem@example.in")
    txn = await _expense(client, headers, wallet)

    first_status, first = await _feedback(client, headers, txn["id"], cats["Shopping"])
    second_status, second = await _feedback(client, headers, txn["id"], cats["Shopping"])
    assert (first_status, first["created"]) == (201, True)
    assert (second_status, second["created"]) == (200, False)
    assert second["feedback_id"] == first["feedback_id"]

    async with session_factory() as s:
        count = (
            await s.execute(
                select(func.count())
                .select_from(MlFeedbackModel)
                .where(MlFeedbackModel.txn_id == UUID(str(txn["id"])))
            )
        ).scalar_one()
    assert count == 1

    # A different answer is a new piece of feedback, not a duplicate.
    third_status, third = await _feedback(client, headers, txn["id"], cats["Groceries"])
    assert (third_status, third["created"]) == (201, True)
    assert third["feedback_id"] != first["feedback_id"]
    assert (await _get_txn(client, headers, txn["id"]))["category_id"] == str(cats["Groceries"])


@pytest.mark.asyncio
async def test_undo_restores_transaction_override_and_seen_merchant(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers, wallet = await _register_and_create_wallet(client, "fb_undo@example.in")
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    txn = await _expense(client, headers, wallet)
    before = await _get_txn(client, headers, txn["id"])
    seen_before = await _seen_before(session_factory, me["id"])

    status, fb = await _feedback(client, headers, txn["id"], cats["Shopping"])
    assert status == 201
    applied = await _get_txn(client, headers, txn["id"])
    assert applied["category_id"] == str(cats["Shopping"])
    assert applied["needs_review"] is False
    assert await _merchant_state(session_factory, me["id"]) == ("Shopping", True)

    undo = await client.post(f"/api/v1/ml/feedback/{fb['feedback_id']}/undo", headers=headers)
    assert undo.status_code == 200, undo.text
    body = undo.json()
    assert body["feedback_id"] == fb["feedback_id"]
    assert body["category_id"] == before["category_id"]
    assert body["needs_review"] == before["needs_review"]
    assert body["undone_at"] is not None

    after = await _get_txn(client, headers, txn["id"])
    for field in ("category_id", "needs_review", "merchant_norm"):
        assert after[field] == before[field], field
    assert await _merchant_state(session_factory, me["id"]) == (None, seen_before)

    # Undone feedback is kept for audit but never used for retraining.
    async with session_factory() as s:
        training = await SqlAlchemyMlRepository(s).list_all_feedback()
    assert all(str(f.id) != fb["feedback_id"] for f in training)

    # Undo twice: same answer, nothing changes.
    again = await client.post(f"/api/v1/ml/feedback/{fb['feedback_id']}/undo", headers=headers)
    assert again.status_code == 200
    assert again.json()["undone_at"] == body["undone_at"]

    # After an undo the same answer can be given again: a new row, not the undone one.
    redo_status, redo = await _feedback(client, headers, txn["id"], cats["Shopping"])
    assert (redo_status, redo["created"]) == (201, True)
    assert redo["feedback_id"] != fb["feedback_id"]


@pytest.mark.asyncio
async def test_undo_restores_previous_override_and_rejects_superseded(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers, wallet = await _register_and_create_wallet(client, "fb_undo_prev@example.in")
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    first_txn = await _expense(client, headers, wallet)
    second_txn = await _expense(client, headers, wallet)

    _, shopping = await _feedback(client, headers, first_txn["id"], cats["Shopping"])
    before_second = await _get_txn(client, headers, second_txn["id"])
    _, groceries = await _feedback(client, headers, second_txn["id"], cats["Groceries"])
    assert (await _merchant_state(session_factory, me["id"]))[0] == "Groceries"

    undo = await client.post(
        f"/api/v1/ml/feedback/{groceries['feedback_id']}/undo", headers=headers
    )
    assert undo.status_code == 200, undo.text
    # The merchant rule goes back to what the earlier correction set, not to nothing.
    assert await _merchant_state(session_factory, me["id"]) == ("Shopping", True)
    assert (await _get_txn(client, headers, second_txn["id"]))["category_id"] == before_second[
        "category_id"
    ]

    # On one transaction, only the latest answer can be undone.
    _, food = await _feedback(client, headers, first_txn["id"], cats["Food & Dining"])
    stale = await client.post(
        f"/api/v1/ml/feedback/{shopping['feedback_id']}/undo", headers=headers
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "FEEDBACK_SUPERSEDED"
    assert (await _get_txn(client, headers, first_txn["id"]))["category_id"] == str(
        cats["Food & Dining"]
    )
    latest = await client.post(f"/api/v1/ml/feedback/{food['feedback_id']}/undo", headers=headers)
    assert latest.status_code == 200
    assert latest.json()["category_id"] == str(cats["Shopping"])


@pytest.mark.asyncio
async def test_isolation_user_b_cannot_undo_user_a_feedback(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers_a, wallet_a = await _register_and_create_wallet(client, "fb_iso_a@example.in")
    headers_b, _ = await _register_and_create_wallet(client, "fb_iso_b@example.in")
    txn = await _expense(client, headers_a, wallet_a)
    _, fb = await _feedback(client, headers_a, txn["id"], cats["Shopping"])

    res = await client.post(f"/api/v1/ml/feedback/{fb['feedback_id']}/undo", headers=headers_b)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "FEEDBACK_NOT_FOUND"
    assert (await _get_txn(client, headers_a, txn["id"]))["category_id"] == str(cats["Shopping"])

    unknown = await client.post(
        "/api/v1/ml/feedback/00000000-0000-0000-0000-000000000000/undo", headers=headers_a
    )
    assert unknown.status_code == 404
