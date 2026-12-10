"""Phase 9b: categorisation is restricted by transaction direction.

Money in (income) may only be Income / Transfers / Investments / Others; money out (expense) is
never Income. Before this, a salary credit could be filed under Bills & Utilities, which then
showed up as an income source in the Money River.
"""

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.repositories.models import CategoryModel, MlPredictionModel

CREDIT_LABELS = {"Income", "Transfers", "Investments", "Others"}


async def _seed_categories(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, UUID]:
    async with session_factory() as session:
        existing = (await session.execute(select(CategoryModel))).scalars().all()
        names = {c.name for c in existing}
        for name in (
            "Income",
            "Transfers",
            "Investments",
            "Others",
            "Food & Dining",
            "Bills & Utilities",
            "Health",
        ):
            if name not in names:
                session.add(CategoryModel(name=name, is_system=True, user_id=None))
        await session.commit()
        rows = (await session.execute(select(CategoryModel))).scalars().all()
        return {c.name: c.id for c in rows}


async def _user(client: AsyncClient, email: str) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Direction"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    wallet = await client.post(
        "/api/v1/wallets",
        json={"name": "Bank", "type": "bank", "currency": "INR", "opening_balance_minor": 0},
        headers=headers,
    )
    assert wallet.status_code == 201
    return headers, wallet.json()["id"]


async def _create(
    client: AsyncClient, headers: dict[str, str], wallet_id: str, txn_type: str, text: str
) -> dict[str, object]:
    res = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet_id,
            "amount_minor": 8_500_000 if txn_type == "income" else 250_000,
            "type": txn_type,
            "merchant_raw": text,
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    got = await client.get(f"/api/v1/transactions/{res.json()['id']}", headers=headers)
    assert got.status_code == 200
    body: dict[str, object] = got.json()
    return body


@pytest.mark.asyncio
async def test_income_is_only_ever_a_credit_label_and_expense_never_income(
    client: AsyncClient,
    test_app: tuple[object, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    cats = await _seed_categories(session_factory)
    by_id = {v: k for k, v in cats.items()}
    headers, wallet_id = await _user(client, "direction@example.in")

    # The exact narration the demo simulator writes for a salary credit.
    salary = await _create(
        client, headers, wallet_id, "income", "NEFT/CR/ACME TECH INDIA PVT LTD SAL"
    )
    pred = salary["prediction"]
    assert isinstance(pred, dict)
    assert pred["predicted_label"] == "Income"
    assert by_id[UUID(str(salary["category_id"]))] == "Income"

    for text in ("SB INTEREST CREDIT", "UPI/REFUND/SWIGGY ORDER 88123/ybl", "AMAZON PAY CASHBACK"):
        credit = await _create(client, headers, wallet_id, "income", text)
        p = credit["prediction"]
        assert isinstance(p, dict)
        assert p["predicted_label"] in CREDIT_LABELS, (text, p["predicted_label"])

    # A credit whose text looks like restaurant spend: restricted, and not auto-applied.
    zomato = await _create(client, headers, wallet_id, "income", "UPI/CR/ZOMATO MEDIA PVT LTD")
    zp = zomato["prediction"]
    assert isinstance(zp, dict)
    assert zp["predicted_label"] in CREDIT_LABELS
    assert zp["band"] != "auto_apply"
    assert zomato["needs_review"] is True

    for text in ("SALARY ADVANCE LOAN EMI DEBIT", "UPI/PAID SALARY TO MAID RAMA/okaxis"):
        debit = await _create(client, headers, wallet_id, "expense", text)
        dp = debit["prediction"]
        assert isinstance(dp, dict)
        assert dp["predicted_label"] != "Income", text

    async with session_factory() as session:
        stored = (await session.execute(select(MlPredictionModel))).scalars().all()
        assert len(stored) == 7  # one prediction per transaction created above


@pytest.mark.asyncio
async def test_live_suggestion_honours_the_direction_it_is_given(client: AsyncClient) -> None:
    headers, _ = await _user(client, "direction_live@example.in")
    free = await client.post(
        "/api/v1/ml/categorize",
        json={"merchant_raw": "UPI/CR/ZOMATO MEDIA PVT LTD"},
        headers=headers,
    )
    credit = await client.post(
        "/api/v1/ml/categorize",
        json={"merchant_raw": "UPI/CR/ZOMATO MEDIA PVT LTD", "type": "income"},
        headers=headers,
    )
    assert free.status_code == credit.status_code == 200
    assert free.json()["predicted_label"] == "Food & Dining"  # unchanged without a direction
    assert credit.json()["predicted_label"] in CREDIT_LABELS
    assert credit.json()["band"] != "auto_apply"
