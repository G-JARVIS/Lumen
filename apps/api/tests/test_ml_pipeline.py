import json
import logging
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings
from lumen_api.repositories.models import MlPredictionModel, TransactionModel
from lumen_api.services.factories import build_ml_service
from lumen_api.services.ml_service import load_categorizer_bundle


async def _register_and_create_wallet(
    client: AsyncClient, email: str
) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "ML Test User",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    wallet_res = await client.post(
        "/api/v1/wallets",
        json={
            "name": "Primary UPI",
            "type": "upi",
            "currency": "INR",
            "opening_balance_minor": 1_000_000,
        },
        headers=headers,
    )
    assert wallet_res.status_code == 201
    return headers, wallet_res.json()["id"]


async def _seed_categories_and_get_map(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, UUID]:
    from lumen_api.repositories.models import CategoryModel

    async with session_factory() as session:
        existing = (await session.execute(select(CategoryModel))).scalars().all()
        if not existing:
            for name in (
                "Food & Dining",
                "Groceries",
                "Transport",
                "Shopping",
                "Bills & Utilities",
                "Entertainment",
                "Health",
                "Travel",
                "Others",
            ):
                session.add(CategoryModel(name=name, is_system=True, user_id=None))
            await session.commit()
            existing = (await session.execute(select(CategoryModel))).scalars().all()
        return {c.name: c.id for c in existing}


@pytest.mark.asyncio
async def test_thresholds_loaded_from_yaml_and_review_triggers(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    await _seed_categories_and_get_map(session_factory)
    headers, _ = await _register_and_create_wallet(client, "ml_thresh@example.in")

    async with session_factory() as session:
        svc = build_ml_service(session, Settings())
        assert svc.thresholds.auto_confidence_min == pytest.approx(0.92)
        assert svc.thresholds.auto_margin_min == pytest.approx(0.70)
        assert svc.thresholds.unseen_score_max == pytest.approx(0.50)
        assert svc.thresholds.require_ab_agreement is False
        assert svc.thresholds.block_ambiguous_auto is True

    # Ambiguous merchant triggers review
    ambig_res = await client.post(
        "/api/v1/ml/categorize",
        json={"merchant_raw": "Amazon India", "description": "UPI/DR/Amazon India"},
        headers=headers,
    )
    assert ambig_res.status_code == 200
    ambig_data = ambig_res.json()
    assert ambig_data["is_ambiguous"] is True
    assert ambig_data["needs_review"] is True
    assert ambig_data["band"] in ("review", "suggest_only")

    # Unseen merchant triggers review
    unseen_res = await client.post(
        "/api/v1/ml/categorize",
        json={"merchant_raw": "Xylophone Quantum Bistro"},
        headers=headers,
    )
    assert unseen_res.status_code == 200
    unseen_data = unseen_res.json()
    assert unseen_data["unseen_score"] > 0.5
    assert unseen_data["needs_review"] is True


@pytest.mark.asyncio
async def test_correction_creates_override_and_next_identical_merchant_categorized(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers, wallet_id = await _register_and_create_wallet(client, "ml_override@example.in")

    with caplog.at_level(logging.INFO, logger="lumen_api.ml.predictions"):
        # Create transaction with unseen merchant -> flagged needs_review
        t1 = await client.post(
            "/api/v1/transactions",
            json={
                "wallet_id": wallet_id,
                "amount_minor": 45000,
                "type": "expense",
                "merchant_raw": "Zorgon Artisanal Roasters",
                "description": "UPI/DR/Zorgon Artisanal Roasters",
            },
            headers=headers,
        )
        assert t1.status_code == 201
        txn1_id = t1.json()["id"]
        assert t1.json()["needs_review"] is True

    # Structured logging check
    log_records = [
        json.loads(r.message) for r in caplog.records if r.name == "lumen_api.ml.predictions"
    ]
    assert len(log_records) >= 1
    assert "model_version" in log_records[0]
    assert "band" in log_records[0]

    # Review queue contains txn1 ranked by uncertainty
    queue_res = await client.get("/api/v1/ml/review-queue", headers=headers)
    assert queue_res.status_code == 200
    q_data = queue_res.json()
    assert q_data["total"] >= 1
    assert any(item["transaction_id"] == txn1_id for item in q_data["items"])

    # Submit feedback correction -> Groceries
    groceries_id = str(cats["Groceries"])
    fb_res = await client.post(
        "/api/v1/ml/feedback",
        json={
            "transaction_id": txn1_id,
            "category_id": groceries_id,
        },
        headers=headers,
    )
    assert fb_res.status_code == 201
    fb_data = fb_res.json()
    assert fb_data["override_saved"] is True
    assert fb_data["seen_merchant_saved"] is True
    assert fb_data["user_label"] == "Groceries"

    # Live suggestion for same merchant now uses override and is not flagged
    live_res = await client.post(
        "/api/v1/ml/categorize",
        json={"merchant_raw": "Zorgon Artisanal Roasters"},
        headers=headers,
    )
    assert live_res.status_code == 200
    assert live_res.json()["predicted_label"] == "Groceries"
    assert live_res.json()["needs_review"] is False
    assert live_res.json()["band"] == "auto_apply"
    assert live_res.json()["unseen_score"] == 0.0
    assert live_res.json()["source"] == "override"

    # Next identical merchant transaction is auto-categorized to Groceries
    t2 = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_id,
            "amount_minor": 32000,
            "type": "expense",
            "merchant_raw": "Zorgon Artisanal Roasters",
            "description": "UPI/DR/Zorgon Artisanal Roasters",
        },
        headers=headers,
    )
    assert t2.status_code == 201
    assert t2.json()["category_id"] == groceries_id
    assert t2.json()["needs_review"] is False


@pytest.mark.asyncio
async def test_failed_model_load_degrades_gracefully(
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    await _seed_categories_and_get_map(session_factory)

    broken_bundle = load_categorizer_bundle(
        model_name="transaction_categorizer",
        artifact_path="ml/artifacts/categorizer/does_not_exist_999.joblib",
    )
    assert broken_bundle.is_fallback is True
    assert broken_bundle.model_name == "rules_fallback"

    async with session_factory() as session:
        ml_service = build_ml_service(
            session,
            Settings(),
            categorizer_bundle=broken_bundle,
        )
        res = await ml_service.predict_live(
            user_id=UUID("00000000-0000-0000-0000-000000000001"),
            merchant_raw="SWIGGY",
            description="UPI/DR/SWIGGY/order",
        )
        assert res.predicted_label == "Food & Dining"
        assert res.confidence == 1.0
        assert res.band.value == "auto_apply"


@pytest.mark.asyncio
async def test_user_isolation_for_predictions_feedback_and_overrides(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers_a, wallet_a = await _register_and_create_wallet(client, "ml_iso_a@example.in")
    headers_b, wallet_b = await _register_and_create_wallet(client, "ml_iso_b@example.in")

    t_a = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_a,
            "amount_minor": 25000,
            "type": "expense",
            "merchant_raw": "Nebula Mystery Store",
        },
        headers=headers_a,
    )
    assert t_a.status_code == 201
    txn_a_id = t_a.json()["id"]

    # User B's review queue must NOT include User A's transaction
    q_b = await client.get("/api/v1/ml/review-queue", headers=headers_b)
    assert q_b.status_code == 200
    assert all(item["transaction_id"] != txn_a_id for item in q_b.json()["items"])

    # User B cannot submit feedback on User A's transaction
    fb_b_on_a = await client.post(
        "/api/v1/ml/feedback",
        json={
            "transaction_id": txn_a_id,
            "category_id": str(cats["Shopping"]),
        },
        headers=headers_b,
    )
    assert fb_b_on_a.status_code == 404

    # User A submits feedback -> creates override for User A only
    fb_a = await client.post(
        "/api/v1/ml/feedback",
        json={
            "transaction_id": txn_a_id,
            "category_id": str(cats["Shopping"]),
        },
        headers=headers_a,
    )
    assert fb_a.status_code == 201

    # User B categorizing the same merchant does NOT get User A's override
    cat_b = await client.post(
        "/api/v1/ml/categorize",
        json={"merchant_raw": "Nebula Mystery Store"},
        headers=headers_b,
    )
    assert cat_b.status_code == 200
    assert cat_b.json()["source"] != "override"
    assert cat_b.json()["needs_review"] is True


@pytest.mark.asyncio
async def test_simulate_month_auto_categorizes_and_correction_changes_next(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories_and_get_map(session_factory)
    headers, wallet_id = await _register_and_create_wallet(client, "ml_sim_month@example.in")

    sim_res = await client.post(
        "/api/v1/demo/simulate",
        json={
            "days": 30,
            "persona": "salaried",
            "seed": 42,
            "wallet_id": wallet_id,
        },
        headers=headers,
    )
    assert sim_res.status_code == 201
    assert sim_res.json()["imported_rows"] > 0

    async with session_factory() as session:
        preds = (await session.execute(select(MlPredictionModel))).scalars().all()
        txns = (await session.execute(select(TransactionModel))).scalars().all()
        assert len(preds) > 0
        assert any(t.category_id is not None and not t.needs_review for t in txns)

    # Now create an ambiguous/unseen transaction, correct it, and verify next prediction changes
    t_custom = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_id,
            "amount_minor": 19900,
            "type": "expense",
            "merchant_raw": "Amazon Fresh Order",
        },
        headers=headers,
    )
    assert t_custom.status_code == 201
    assert t_custom.json()["needs_review"] is True

    fb = await client.post(
        "/api/v1/ml/feedback",
        json={
            "transaction_id": t_custom.json()["id"],
            "category_id": str(cats["Groceries"]),
        },
        headers=headers,
    )
    assert fb.status_code == 201

    next_pred = await client.post(
        "/api/v1/ml/categorize",
        json={"merchant_raw": "Amazon Fresh Order"},
        headers=headers,
    )
    assert next_pred.status_code == 200
    assert next_pred.json()["predicted_label"] == "Groceries"
    assert next_pred.json()["needs_review"] is False
    assert next_pred.json()["source"] == "override"
