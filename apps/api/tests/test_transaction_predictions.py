"""Phase 9 / Stage 0.1 — the latest categoriser prediction is embedded in transaction responses."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.repositories.ml_repo import SqlAlchemyMlRepository
from lumen_api.repositories.models import MlPredictionModel
from tests.test_ml_pipeline import _register_and_create_wallet, _seed_categories_and_get_map

PREDICTION_KEYS = {
    "prediction_id",
    "predicted_label",
    "confidence",
    "margin",
    "band",
    "is_ambiguous",
    "unseen_score",
    "explanation",
    "model_name",
    "model_version",
    "created_at",
}


async def _expense(
    client: AsyncClient, headers: dict[str, str], wallet_id: str, merchant: str, amount: int
) -> dict[str, object]:
    res = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_id,
            "amount_minor": amount,
            "type": "expense",
            "merchant_raw": merchant,
            "description": f"UPI/DR/{merchant}",
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    body: dict[str, object] = res.json()
    return body


@pytest.mark.asyncio
async def test_prediction_embedded_on_create_get_and_list(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    await _seed_categories_and_get_map(session_factory)
    headers, wallet_id = await _register_and_create_wallet(client, "pred_embed@example.in")

    created = await _expense(client, headers, wallet_id, "Swiggy", 45_000)
    pred = created["prediction"]
    assert isinstance(pred, dict)
    assert set(pred) == PREDICTION_KEYS
    assert pred["band"] in {"auto_apply", "review", "suggest_only"}
    assert 0.0 <= pred["confidence"] <= 1.0
    assert isinstance(pred["explanation"], list)
    assert all(isinstance(f, str) for f in pred["explanation"])
    # needs_review on the row agrees with the band of its prediction
    assert created["needs_review"] is (pred["band"] != "auto_apply")

    got = await client.get(f"/api/v1/transactions/{created['id']}", headers=headers)
    assert got.status_code == 200
    assert got.json()["prediction"]["prediction_id"] == pred["prediction_id"]

    listed = await client.get("/api/v1/transactions", headers=headers)
    assert listed.status_code == 200
    row = next(i for i in listed.json()["items"] if i["id"] == created["id"])
    assert row["prediction"] == got.json()["prediction"]


@pytest.mark.asyncio
async def test_transfers_have_no_prediction(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    await _seed_categories_and_get_map(session_factory)
    headers, wallet_a = await _register_and_create_wallet(client, "pred_transfer@example.in")
    w2 = await client.post(
        "/api/v1/wallets",
        json={"name": "Cash", "type": "cash", "opening_balance_minor": 0},
        headers=headers,
    )
    assert w2.status_code == 201
    tr = await client.post(
        f"/api/v1/wallets/{wallet_a}/transfer",
        json={"to_wallet_id": w2.json()["id"], "amount_minor": 10_000},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text

    listed = (await client.get("/api/v1/transactions", headers=headers)).json()["items"]
    transfers = [i for i in listed if i["type"] == "transfer"]
    assert len(transfers) == 2
    assert all(i["prediction"] is None for i in transfers)


@pytest.mark.asyncio
async def test_latest_prediction_wins(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    await _seed_categories_and_get_map(session_factory)
    headers, wallet_id = await _register_and_create_wallet(client, "pred_latest@example.in")
    created = await _expense(client, headers, wallet_id, "Zepto", 30_000)
    txn_id = UUID(str(created["id"]))
    user_id = UUID(str(created["user_id"]))

    newer_id = uuid4()
    async with session_factory() as session:
        session.add(
            MlPredictionModel(
                id=newer_id,
                user_id=user_id,
                txn_id=txn_id,
                model_name="categorizer",
                model_version="test-newer",
                predicted_label="Groceries",
                confidence=0.97,
                band="auto_apply",
                margin=0.9,
                is_ambiguous=False,
                unseen_score=0.0,
                explanation={"top_features": ["zepto"], "source": "test"},
                created_at=datetime.now(UTC) + timedelta(minutes=5),
            )
        )
        await session.commit()

    got = (await client.get(f"/api/v1/transactions/{txn_id}", headers=headers)).json()
    assert got["prediction"]["prediction_id"] == str(newer_id)
    assert got["prediction"]["model_version"] == "test-newer"
    assert got["prediction"]["explanation"] == ["zepto"]


@pytest.mark.asyncio
async def test_isolation_predictions_are_user_scoped(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    """User B can never read User A's predictions, through the API or the repository."""
    _, session_factory = test_app
    await _seed_categories_and_get_map(session_factory)
    headers_a, wallet_a = await _register_and_create_wallet(client, "pred_iso_a@example.in")
    headers_b, _ = await _register_and_create_wallet(client, "pred_iso_b@example.in")
    txn_a = await _expense(client, headers_a, wallet_a, "Nebula Mystery Store", 25_000)
    assert txn_a["prediction"] is not None

    # API: B cannot fetch A's transaction (and so its prediction); B's list never contains it.
    assert (
        await client.get(f"/api/v1/transactions/{txn_a['id']}", headers=headers_b)
    ).status_code == 404
    b_items = (await client.get("/api/v1/transactions", headers=headers_b)).json()["items"]
    assert all(i["id"] != txn_a["id"] for i in b_items)

    # Repository: even with A's transaction id in hand, B's scope returns nothing.
    me_b = (await client.get("/api/v1/auth/me", headers=headers_b)).json()
    async with session_factory() as session:
        repo = SqlAlchemyMlRepository(session)
        leaked = await repo.get_latest_predictions_for_txns(
            UUID(me_b["id"]), [UUID(str(txn_a["id"]))]
        )
        assert leaked == {}
        own = await repo.get_latest_predictions_for_txns(
            UUID(str(txn_a["user_id"])), [UUID(str(txn_a["id"]))]
        )
        assert set(own) == {UUID(str(txn_a["id"]))}


@pytest.mark.asyncio
async def test_list_query_count_does_not_grow_with_page_size(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    """Predictions are batch-loaded: listing 3 or 12 rows costs the same number of queries."""
    _, session_factory = test_app
    await _seed_categories_and_get_map(session_factory)
    headers, wallet_id = await _register_and_create_wallet(client, "pred_nplus1@example.in")
    for i in range(12):
        await _expense(client, headers, wallet_id, ["Swiggy", "Uber", "Zepto"][i % 3], 10_000 + i)

    engine = session_factory.kw["bind"]
    statements: list[str] = []

    def _count(_conn: object, _cursor: object, stmt: str, *_args: object) -> None:
        statements.append(stmt)

    event.listen(engine.sync_engine, "before_cursor_execute", _count)
    try:
        statements.clear()
        small = await client.get("/api/v1/transactions?limit=3", headers=headers)
        n_small = len(statements)
        statements.clear()
        large = await client.get("/api/v1/transactions?limit=12", headers=headers)
        n_large = len(statements)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _count)

    assert small.status_code == 200 and large.status_code == 200
    assert len(large.json()["items"]) == 12
    assert all(i["prediction"] is not None for i in large.json()["items"])
    assert n_large == n_small, (n_small, n_large)
