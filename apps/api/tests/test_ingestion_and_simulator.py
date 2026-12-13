from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from ml.data.simulator import Persona, generate_transactions
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.entities import TransactionType
from lumen_api.domain.errors import ValidationError
from lumen_api.ingestion import SimulatorSource, SmsAlertParser
from lumen_api.repositories.category_repo import SqlAlchemyCategoryRepository
from lumen_api.repositories.import_batch_repo import SqlAlchemyImportBatchRepository
from lumen_api.repositories.transaction_repo import SqlAlchemyTransactionRepository
from lumen_api.repositories.user_repo import SqlAlchemyUserRepository
from lumen_api.repositories.wallet_repo import SqlAlchemyWalletRepository
from lumen_api.services.ingestion_service import IngestionService

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


async def _register_and_create_wallet(
    client: AsyncClient, email: str, wallet_name: str = "HDFC Bank"
) -> tuple[dict[str, str], str]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": "Ingestion User",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    wallet = (
        await client.post(
            "/api/v1/wallets",
            headers=headers,
            json={"name": wallet_name, "type": "bank", "opening_balance_minor": 0},
        )
    ).json()
    return headers, wallet["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fixture_name", "expected_delim", "expected_date_fmt", "expected_rows"),
    [
        ("generic_statement.csv", ",", "%Y-%m-%d", 6),
        ("hdfc_statement.csv", ";", "%d/%m/%Y", 5),
        ("sbi_statement.csv", "\t", "%d %b %Y", 4),
    ],
)
async def test_csv_upload_preview_confirm_and_idempotent_reupload(
    client: AsyncClient,
    fixture_name: str,
    expected_delim: str,
    expected_date_fmt: str,
    expected_rows: int,
) -> None:
    headers, wallet_id = await _register_and_create_wallet(client, f"csv_{fixture_name}@example.in")
    csv_text = (FIXTURES_DIR / fixture_name).read_text(encoding="utf-8")

    # 1. Upload via multipart/form-data
    upload_resp = await client.post(
        "/api/v1/ingestion/csv/upload",
        headers=headers,
        files={"file": (fixture_name, csv_text.encode("utf-8"), "text/csv")},
    )
    assert upload_resp.status_code == 200, upload_resp.text
    upload_data = upload_resp.json()
    assert upload_data["filename"] == fixture_name
    assert upload_data["detected_delimiter"] == expected_delim
    assert upload_data["detected_date_format"] == expected_date_fmt
    assert upload_data["total_rows"] == expected_rows
    mapping = upload_data["suggested_mapping"]
    upload_id = upload_data["upload_id"]

    # 2. Preview before import (no duplicates)
    preview_resp = await client.post(
        "/api/v1/ingestion/csv/preview",
        headers=headers,
        json={
            "upload_id": upload_id,
            "wallet_id": wallet_id,
            "mapping": mapping,
            "delimiter": expected_delim,
            "date_format": expected_date_fmt,
        },
    )
    assert preview_resp.status_code == 200, preview_resp.text
    preview_data = preview_resp.json()
    assert len(preview_data["rows"]) == expected_rows
    assert preview_data["duplicate_count"] == 0
    assert all(not r["is_duplicate"] for r in preview_data["rows"])

    # 3. Confirm import
    confirm_resp = await client.post(
        "/api/v1/ingestion/csv/confirm",
        headers=headers,
        json={
            "upload_id": upload_id,
            "wallet_id": wallet_id,
            "mapping": mapping,
            "delimiter": expected_delim,
            "date_format": expected_date_fmt,
        },
    )
    assert confirm_resp.status_code == 202, confirm_resp.text
    confirm_data = confirm_resp.json()
    assert confirm_data["total_rows"] == expected_rows
    assert confirm_data["imported_rows"] == expected_rows
    assert confirm_data["duplicates_skipped"] == 0
    assert confirm_data["message"] == "duplicates skipped: 0"
    assert confirm_data["batch"]["status"] == "completed"

    # 4. Preview after import flags all rows as duplicates
    preview_after = await client.post(
        "/api/v1/ingestion/csv/preview",
        headers=headers,
        json={
            "upload_id": upload_id,
            "wallet_id": wallet_id,
            "mapping": mapping,
        },
    )
    assert preview_after.status_code == 200
    assert preview_after.json()["duplicate_count"] == expected_rows

    # 5. Re-uploading the same CSV is idempotent (no duplicates created)
    reupload_confirm = await client.post(
        "/api/v1/ingestion/csv/confirm",
        headers=headers,
        json={
            "csv_content": csv_text,
            "filename": fixture_name,
            "wallet_id": wallet_id,
            "mapping": mapping,
        },
    )
    assert reupload_confirm.status_code == 202
    reupload_data = reupload_confirm.json()
    assert reupload_data["imported_rows"] == 0
    assert reupload_data["duplicates_skipped"] == expected_rows
    assert reupload_data["message"] == f"duplicates skipped: {expected_rows}"

    # Verify exact transaction count in ledger
    txns = (await client.get("/api/v1/transactions?limit=100", headers=headers)).json()
    assert len(txns["items"]) == expected_rows


@pytest.mark.asyncio
async def test_csv_preview_caps_at_20_rows(client: AsyncClient) -> None:
    headers, wallet_id = await _register_and_create_wallet(client, "csv25@example.in")
    lines = ["date,description,amount"]
    for i in range(1, 26):
        lines.append(f"2026-11-{i:02d},UPI/10000000{i}/SWIGGY/okaxis,-{100 + i}.00")
    csv_text = "\n".join(lines)

    upload = (
        await client.post(
            "/api/v1/ingestion/csv/upload",
            headers=headers,
            json={"filename": "25rows.csv", "csv_content": csv_text},
        )
    ).json()

    preview = (
        await client.post(
            "/api/v1/ingestion/csv/preview",
            headers=headers,
            json={
                "upload_id": upload["upload_id"],
                "wallet_id": wallet_id,
                "mapping": upload["suggested_mapping"],
            },
        )
    ).json()
    assert preview["total_rows"] == 25
    assert len(preview["rows"]) == 20


@pytest.mark.asyncio
async def test_ingestion_hands_each_batch_to_one_background_job(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
) -> None:
    _, session_factory = test_app
    dispatched: list[tuple[UUID, UUID]] = []

    def _dispatch(user_id: UUID, batch_id: UUID) -> None:
        dispatched.append((user_id, batch_id))

    async with session_factory() as session:
        user = await SqlAlchemyUserRepository(session).create(
            email="events_ingest@example.in",
            password_hash="hashed",
            full_name="Event User",
        )
        service = IngestionService(
            transaction_repo=SqlAlchemyTransactionRepository(session),
            wallet_repo=SqlAlchemyWalletRepository(session),
            category_repo=SqlAlchemyCategoryRepository(session),
            import_batch_repo=SqlAlchemyImportBatchRepository(session),
            batch_dispatcher=_dispatch,
        )
        source = SimulatorSource(
            persona="salaried",
            days=7,
            start_date=date(2026, 11, 1),
            seed=42,
        )
        result = await service.ingest(
            user_id=user.id,
            source=source,
            auto_provision_demo_wallets=True,
        )
        assert result.imported_rows > 0
        # One hand-off per import (not one event per row); the batch waits for the worker.
        assert dispatched == [(user.id, result.batch.id)]
        assert result.batch.status.value == "processing"
        assert result.batch.imported_rows == result.imported_rows
        assert result.batch.processed_rows == 0

        # Re-importing the same rows stores nothing and dispatches nothing.
        again = await service.ingest(
            user_id=user.id, source=source, auto_provision_demo_wallets=True
        )
        assert again.imported_rows == 0
        assert again.batch.status.value == "completed"
        assert len(dispatched) == 1


@pytest.mark.parametrize("persona", [Persona.STUDENT, Persona.SALARIED, Persona.FREELANCER])
def test_simulator_30_days_volume_determinism_and_realism(persona: Persona) -> None:
    txns_a = generate_transactions(
        persona=persona,
        days=30,
        start_date=date(2026, 10, 1),
        seed=123,
    )
    txns_b = generate_transactions(
        persona=persona,
        days=30,
        start_date=date(2026, 10, 1),
        seed=123,
    )
    assert txns_a == txns_b
    assert 95 <= len(txns_a) <= 165
    wallets = {t.wallet_type for t in txns_a}
    assert len(wallets) >= 3
    assert all(isinstance(t.amount_minor, int) and t.amount_minor > 0 for t in txns_a)
    assert any(t.merchant_raw.startswith("UPI/") for t in txns_a)


@pytest.mark.asyncio
async def test_demo_simulate_30_days_across_wallets_and_stream(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
) -> None:
    app, _ = test_app
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "demo_user@example.in",
            "password": "Password123!",
            "full_name": "Demo",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 30-day simulation provisions wallets and creates ~100-150 transactions across them, plus the
    # two legs of each transfer between them
    sim_resp = await client.post(
        "/api/v1/demo/simulate",
        headers=headers,
        json={
            "days": 30,
            "persona": "salaried",
            "seed": 42,
            "start_date": "2026-09-01",
        },
    )
    assert sim_resp.status_code == 202, sim_resp.text
    sim_data = sim_resp.json()
    listed = await client.get("/api/v1/transactions?type=transfer&limit=100", headers=headers)
    transfer_legs = len(listed.json()["items"])
    assert transfer_legs > 0 and transfer_legs % 2 == 0
    assert 100 <= sim_data["imported_rows"] - transfer_legs <= 150
    assert sim_data["batch"]["source"] == "simulator"

    wallets = (await client.get("/api/v1/wallets", headers=headers)).json()
    assert len(wallets) >= 3

    # SSE stream emits events when enabled
    stream_resp = await client.get(
        "/api/v1/demo/stream?persona=student&days=7&seed=99&interval_seconds=0&max_events=3",
        headers=headers,
    )
    assert stream_resp.status_code == 200
    assert stream_resp.headers["content-type"].startswith("text/event-stream")
    assert stream_resp.text.count("event: transaction") == 3

    # SSE stream returns 403 when disabled
    app.dependency_overrides[get_settings] = lambda: Settings(
        jwt_secret_key="test-secret-key-for-lumen-pytest-only-32chars",
        demo_stream_enabled=False,
    )
    disabled_resp = await client.get("/api/v1/demo/stream", headers=headers)
    assert disabled_resp.status_code == 403


def test_sms_alert_parser_patterns() -> None:
    parser = SmsAlertParser()

    hdfc = parser.parse(
        "Rs.450.00 debited from a/c **1234 on 15-11-26 to VPA swiggy@okaxis (UPI Ref No 402918334)."
    )
    assert hdfc.amount_minor == 45000
    assert hdfc.txn_type == TransactionType.EXPENSE
    assert hdfc.merchant_raw == "SWIGGY"
    assert hdfc.external_id == "402918334"

    sbi = parser.parse(
        "Dear UPI user A/C X1234 debited by 1250.50 on date 15Nov26 trf to ZOMATO Refno 519204811."
    )
    assert sbi.amount_minor == 125050
    assert sbi.txn_type == TransactionType.EXPENSE
    assert sbi.merchant_raw == "ZOMATO"
    assert sbi.external_id == "519204811"

    neft = parser.parse(
        "INR 50,000.00 credited to your A/c XX5678 on 01-11-2026 by NEFT Ref 000918273."
    )
    assert neft.amount_minor == 5000000
    assert neft.txn_type == TransactionType.INCOME
    assert neft.external_id == "000918273"

    with pytest.raises(ValidationError):
        parser.parse("Your OTP for login is 889911.")


@pytest.mark.asyncio
async def test_sms_ingest_endpoint_and_user_isolation(client: AsyncClient) -> None:
    headers_a, wallet_a = await _register_and_create_wallet(client, "iso_a@example.in")
    headers_b, wallet_b = await _register_and_create_wallet(client, "iso_b@example.in")

    sms_text = (
        "Rs.349.00 debited from a/c **1234 on 15-11-26 to VPA swiggy@okaxis "
        "(UPI Ref No 402918334)."
    )
    r1 = await client.post(
        "/api/v1/ingestion/sms",
        headers=headers_a,
        json={"wallet_id": wallet_a, "text": sms_text},
    )
    assert r1.status_code == 201
    assert r1.json()["imported_rows"] == 1

    # Same SMS re-submitted for User A is skipped
    r2 = await client.post(
        "/api/v1/ingestion/sms",
        headers=headers_a,
        json={"wallet_id": wallet_a, "text": sms_text},
    )
    assert r2.status_code == 201
    assert r2.json()["imported_rows"] == 0
    assert r2.json()["duplicates_skipped"] == 1

    # User A's CSV upload_id cannot be accessed by User B
    csv_text = (FIXTURES_DIR / "generic_statement.csv").read_text(encoding="utf-8")
    up_a = (
        await client.post(
            "/api/v1/ingestion/csv/upload",
            headers=headers_a,
            json={"filename": "a.csv", "csv_content": csv_text},
        )
    ).json()

    cross_preview = await client.post(
        "/api/v1/ingestion/csv/preview",
        headers=headers_b,
        json={
            "upload_id": up_a["upload_id"],
            "wallet_id": wallet_b,
            "mapping": up_a["suggested_mapping"],
        },
    )
    assert cross_preview.status_code == 404

    # User B can independently import the exact same CSV without colliding with User A's row_hashes
    imp_a = await client.post(
        "/api/v1/ingestion/csv/confirm",
        headers=headers_a,
        json={
            "upload_id": up_a["upload_id"],
            "wallet_id": wallet_a,
            "mapping": up_a["suggested_mapping"],
        },
    )
    assert imp_a.status_code == 202
    assert imp_a.json()["imported_rows"] == 6

    imp_b = await client.post(
        "/api/v1/ingestion/csv/confirm",
        headers=headers_b,
        json={
            "csv_content": csv_text,
            "wallet_id": wallet_b,
            "mapping": up_a["suggested_mapping"],
        },
    )
    assert imp_b.status_code == 202
    assert imp_b.json()["imported_rows"] == 6
