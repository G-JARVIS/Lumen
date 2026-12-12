"""Seed safety: the demo commands never delete silently, and never touch a non-demo account."""

from __future__ import annotations

import io
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api import cli
from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.errors import ConflictError
from lumen_api.repositories.models import UserModel
from lumen_api.repositories.user_repo import SqlAlchemyUserDataRepository
from lumen_api.services import factories
from lumen_api.services.database_backup import BackupError, pg_dump_backup
from lumen_api.services.factories import build_demo_service

EMAIL = "demo@example.com"
OWN_PASSWORD = "StrongPassword123!"
TestApp = tuple[FastAPI, async_sessionmaker[AsyncSession]]


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "jwt_secret_key": "test-secret-key-for-lumen-pytest-only-32chars",
        "auth_rate_limit_requests": 50,
        "demo_mode_enabled": True,
        "demo_user_email": EMAIL,
        "demo_user_password": SecretStr("demo-password-for-tests-only"),
        "admin_token": SecretStr("admin-token-for-tests-only"),
        "registration_enabled": True,
    }
    return Settings(**{**base, **overrides})


ADMIN = {"X-Admin-Token": "admin-token-for-tests-only"}


async def _ordinary_account(client: AsyncClient, email: str = EMAIL) -> dict[str, str]:
    """A normal sign-up that happens to use the demo address, with a wallet and a transaction."""
    res = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": OWN_PASSWORD, "full_name": "P"}
    )
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    wallet = await client.post(
        "/api/v1/wallets", headers=headers, json={"name": "Mine", "type": "bank"}
    )
    txn = await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": wallet.json()["id"],
            "amount_minor": 12345,
            "type": "expense",
            "description": "Coffee",
            "occurred_at": "2026-12-01T10:00:00Z",
        },
    )
    assert txn.status_code == 201, txn.text
    return headers


async def _snapshot(factory: async_sessionmaker[AsyncSession], email: str) -> tuple[Any, ...]:
    async with factory() as session:
        user = (
            await session.execute(select(UserModel).where(UserModel.email == email))
        ).scalar_one()
        rows = await SqlAlchemyUserDataRepository(session).count_user_data(user.id)
        return user.id, user.password_hash, user.is_demo, rows


@pytest.fixture
async def demo_app(test_app: TestApp) -> AsyncIterator[TestApp]:
    app, factory = test_app
    app.dependency_overrides[get_settings] = lambda: _settings()
    yield app, factory


async def test_existing_unflagged_account_is_refused_and_left_untouched(
    demo_app: TestApp, client: AsyncClient, backups: list[str]
) -> None:
    _, factory = demo_app
    await _ordinary_account(client)
    before = await _snapshot(factory, EMAIL)
    assert before[2] is False and before[3]["transactions"] == 1

    async with factory() as session:
        service = build_demo_service(session, _settings())
        with pytest.raises(ConflictError, match="not flagged as a demo account") as err:
            await service.plan()
        assert err.value.code == "DEMO_ACCOUNT_NOT_FLAGGED"
        # Confirmation does not override the flag.
        with pytest.raises(ConflictError, match="not flagged as a demo account"):
            await service.seed(confirmed=True)
    reset = await client.post("/api/v1/admin/demo/reset", headers=ADMIN, json={"confirm": True})
    assert reset.status_code == 409
    assert reset.json()["error"]["code"] == "DEMO_ACCOUNT_NOT_FLAGGED"

    assert await _snapshot(factory, EMAIL) == before  # same rows, same password hash, same flag
    assert backups == []


async def test_password_less_sign_in_never_opens_an_unflagged_account(
    demo_app: TestApp, client: AsyncClient
) -> None:
    headers = await _ordinary_account(client)
    res = await client.post("/api/v1/auth/demo")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "DEMO_ACCOUNT_NOT_FLAGGED"
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    assert me["is_demo"] is False


async def test_purge_query_itself_refuses_a_non_demo_user(
    demo_app: TestApp, client: AsyncClient
) -> None:
    _, factory = demo_app
    await _ordinary_account(client, "someone@example.com")
    before = await _snapshot(factory, "someone@example.com")
    async with factory() as session:
        with pytest.raises(ConflictError, match="not flagged is_demo"):
            await SqlAlchemyUserDataRepository(session).purge_demo_data(UUID(str(before[0])))
    assert await _snapshot(factory, "someone@example.com") == before


async def test_without_confirmation_nothing_is_deleted_and_counts_are_reported(
    demo_app: TestApp, client: AsyncClient, backups: list[str]
) -> None:
    _, factory = demo_app
    async with factory() as session:  # a first seed deletes nothing, so it needs no confirmation
        first = await build_demo_service(session, _settings()).seed()
    assert first.created_user is True and first.backup is None and first.purged_rows == {}
    before = await _snapshot(factory, EMAIL)
    assert before[2] is True

    for body in ({}, {"confirm": False}):
        res = await client.post("/api/v1/admin/demo/reset", headers=ADMIN, json=body)
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "DEMO_RESET_NOT_CONFIRMED"
        assert "wallets 4" in res.json()["error"]["message"]
    assert (await client.post("/api/v1/admin/demo/reset", headers=ADMIN)).status_code == 422
    assert await _snapshot(factory, EMAIL) == before
    assert backups == []

    # Confirmed: one backup, and exactly the announced rows are removed.
    async with factory() as session:
        done = await build_demo_service(session, _settings()).seed(confirmed=True)
    assert backups == ["before-demo-reset"]
    assert done.purged_rows == before[3]


async def test_failed_backup_stops_the_reset(
    demo_app: TestApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, factory = demo_app
    async with factory() as session:
        await build_demo_service(session, _settings()).seed()
    before = await _snapshot(factory, EMAIL)

    async def _broken(reason: str) -> Any:
        raise BackupError("disk full.")

    monkeypatch.setattr(factories, "build_database_backup", lambda _settings: _broken)
    async with factory() as session:
        with pytest.raises(BackupError, match="Nothing was deleted"):
            await build_demo_service(session, _settings()).seed(confirmed=True)
    assert await _snapshot(factory, EMAIL) == before


async def test_mark_demo_adopts_an_existing_account_without_deleting(
    demo_app: TestApp, client: AsyncClient
) -> None:
    _, factory = demo_app
    async with factory() as session:
        with pytest.raises(ConflictError, match="seed-demo"):
            await build_demo_service(session, _settings()).mark_demo()
    await _ordinary_account(client)
    await _ordinary_account(client, "other@example.com")
    before = await _snapshot(factory, EMAIL)
    async with factory() as session:
        await build_demo_service(session, _settings()).mark_demo()
    after = await _snapshot(factory, EMAIL)
    assert after == (before[0], before[1], True, before[3])
    assert (await _snapshot(factory, "other@example.com"))[2] is False


async def test_pg_dump_backup_refuses_a_non_postgres_database(tmp_path: Path) -> None:
    with pytest.raises(BackupError, match="PostgreSQL"):
        await pg_dump_backup("sqlite+aiosqlite:///:memory:", tmp_path)("x")
    assert list(tmp_path.iterdir()) == []


# --- the command line ---------------------------------------------------------------------------


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_cli_confirmation_needs_yes_or_the_typed_email(monkeypatch: pytest.MonkeyPatch) -> None:
    cli._confirm(EMAIL, assume_yes=True)

    monkeypatch.setattr(sys, "stdin", io.StringIO("demo@example.com\n"))  # piped, not a terminal
    with pytest.raises(ConflictError, match="--yes"):
        cli._confirm(EMAIL, assume_yes=False)

    monkeypatch.setattr(sys, "stdin", _Tty("y\n"))
    with pytest.raises(ConflictError, match="Cancelled"):
        cli._confirm(EMAIL, assume_yes=False)

    monkeypatch.setattr(sys, "stdin", _Tty(f"{EMAIL}\n"))
    cli._confirm(EMAIL, assume_yes=False)


async def test_cli_without_yes_deletes_nothing(
    demo_app: TestApp,
    backups: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, factory = demo_app

    class _Engine:
        async def dispose(self) -> None: ...

    monkeypatch.setattr(cli, "get_settings", _settings)
    monkeypatch.setattr(cli, "create_isolated_session_factory", lambda: (_Engine(), factory))
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    await cli._seed_demo(assume_yes=False)  # creates the account: nothing to delete
    before = await _snapshot(factory, EMAIL)

    with pytest.raises(ConflictError, match="--yes"):
        await cli._seed_demo(assume_yes=False)
    printed = capsys.readouterr().err
    assert "wallets" in printed and "total" in printed
    assert await _snapshot(factory, EMAIL) == before
    assert backups == []

    summary = await cli._seed_demo(assume_yes=True)
    assert summary["purged_rows"] == before[3]
    assert backups == ["before-demo-reset"]
