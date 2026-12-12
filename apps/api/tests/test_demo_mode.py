"""Single-tenant demo mode: closed registration, the seeded demo user, reset, account guards."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings, get_settings
from lumen_api.services.factories import build_demo_service

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo-password-for-tests-only"
ADMIN_TOKEN = "admin-token-for-tests-only"
CONFIRM = {"confirm": True}


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "jwt_secret_key": "test-secret-key-for-lumen-pytest-only-32chars",
        "auth_rate_limit_requests": 50,
        "auth_rate_limit_window_seconds": 60,
    }
    base.update(overrides)
    return Settings(**base)


def _demo_settings(**overrides: Any) -> Settings:
    demo: dict[str, Any] = {
        "demo_mode_enabled": True,
        "demo_user_email": DEMO_EMAIL,
        "demo_user_password": SecretStr(DEMO_PASSWORD),
        "admin_token": SecretStr(ADMIN_TOKEN),
        "registration_enabled": False,
    }
    demo.update(overrides)
    return _settings(**demo)


def _use(app: FastAPI, settings: Settings) -> None:
    app.dependency_overrides[get_settings] = lambda: settings


async def _seed(
    factory: async_sessionmaker[AsyncSession], settings: Settings, *, confirmed: bool = False
) -> str:
    async with factory() as session:
        result = await build_demo_service(session, settings).seed(confirmed=confirmed)
    return str(result.user_id)


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Person"},
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def test_registration_closed_returns_403_with_message(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]], client: AsyncClient
) -> None:
    app, _ = test_app
    _use(app, _settings(registration_enabled=False))
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": "new@example.com", "password": "StrongPassword123!"},
    )
    assert res.status_code == 403
    body = res.json()["error"]
    assert body["code"] == "AUTH_REGISTRATION_CLOSED"
    assert "Registration is closed" in body["message"]
    config = (await client.get("/api/v1/auth/config")).json()
    assert config == {"registration_enabled": False, "demo_enabled": False}


async def test_registration_defaults_closed_in_production_open_elsewhere(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]], client: AsyncClient
) -> None:
    app, _ = test_app
    _use(app, _settings(app_env="production"))
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": "prod@example.com", "password": "StrongPassword123!"},
    )
    assert res.status_code == 403

    _use(app, _settings(app_env="development"))
    assert (await client.get("/api/v1/auth/config")).json()["registration_enabled"] is True
    await _register(client, "dev@example.com")


async def test_demo_user_is_seeded_enters_and_is_locked(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]], client: AsyncClient
) -> None:
    app, factory = test_app
    settings = _demo_settings()
    _use(app, settings)
    await _seed(factory, settings)

    assert (await client.get("/api/v1/auth/config")).json() == {
        "registration_enabled": False,
        "demo_enabled": True,
    }
    entered = await client.post("/api/v1/auth/demo")
    assert entered.status_code == 200, entered.text
    assert entered.json()["user"]["is_demo"] is True
    assert entered.json()["user"]["email"] == DEMO_EMAIL
    headers = {"Authorization": f"Bearer {entered.json()['access_token']}"}

    wallets = (await client.get("/api/v1/wallets", headers=headers)).json()
    assert sorted(w["type"] for w in wallets) == ["bank", "cash", "credit_card", "upi"]
    goals = (await client.get("/api/v1/goals", headers=headers)).json()
    assert {g["name"] for g in goals} == {"Emergency fund", "Goa trip"}
    budgets = (await client.get("/api/v1/budgets", headers=headers)).json()
    # Six categories for this month and the previous one, so a replayed history has budgets.
    assert len(budgets) == 12
    assert len({b["month"] for b in budgets}) == 2
    assert all(b["amount_minor"] > 0 for b in budgets)

    # The password login works too (it is how an operator signs in).
    login = await client.post(
        "/api/v1/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}
    )
    assert login.status_code == 200

    pw = await client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": DEMO_PASSWORD, "new_password": "another-password-1"},
    )
    assert pw.status_code == 403
    assert pw.json()["error"]["code"] == "DEMO_ACCOUNT_LOCKED"
    gone = await client.request(
        "DELETE", "/api/v1/auth/account", headers=headers, json={"password": DEMO_PASSWORD}
    )
    assert gone.status_code == 403
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200


async def test_enter_demo_is_404_when_disabled_or_not_seeded(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]], client: AsyncClient
) -> None:
    app, _ = test_app
    _use(app, _settings())
    res = await client.post("/api/v1/auth/demo")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "DEMO_DISABLED"

    _use(app, _demo_settings())
    res = await client.post("/api/v1/auth/demo")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "DEMO_NOT_SEEDED"


async def test_reset_demo_is_admin_only_and_restores_seeded_state(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    backups: list[str],
) -> None:
    app, factory = test_app
    settings = _demo_settings()
    _use(app, settings)
    demo_id = await _seed(factory, settings)

    token = (await client.post("/api/v1/auth/demo")).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    wallets = (await client.get("/api/v1/wallets", headers=headers)).json()
    bank = next(w for w in wallets if w["type"] == "bank")
    created = await client.post(
        "/api/v1/transactions",
        headers=headers,
        json={
            "wallet_id": bank["id"],
            "amount_minor": 12345,
            "type": "expense",
            "description": "Coffee",
            "occurred_at": "2026-12-01T10:00:00Z",
        },
    )
    assert created.status_code == 201, created.text
    await client.post("/api/v1/wallets", headers=headers, json={"name": "Extra", "type": "savings"})

    # No token configured: the endpoint does not exist.
    _use(app, _demo_settings(admin_token=None))
    assert (await client.post("/api/v1/admin/demo/reset", json=CONFIRM)).status_code == 404
    _use(app, settings)
    assert (await client.post("/api/v1/admin/demo/reset", json=CONFIRM)).status_code == 403
    wrong = await client.post(
        "/api/v1/admin/demo/reset", json=CONFIRM, headers={"X-Admin-Token": "nope"}
    )
    assert wrong.status_code == 403
    # A signed-in demo user is not an admin either.
    assert (
        await client.post("/api/v1/admin/demo/reset", json=CONFIRM, headers=headers)
    ).status_code == 403

    reset = await client.post(
        "/api/v1/admin/demo/reset", json=CONFIRM, headers={"X-Admin-Token": ADMIN_TOKEN}
    )
    assert reset.status_code == 200, reset.text
    body = reset.json()
    assert body["user_id"] == demo_id
    assert body["created_user"] is False
    assert body["purged_rows"]["transactions"] == 1
    assert body["purged_rows"]["wallets"] == 5
    assert body["backup_file"] == "fake-1.dump"
    assert len(backups) == 1

    # Same user id, so the demo session survives the reset; the data is back to the seed.
    assert (await client.get("/api/v1/transactions", headers=headers)).json()["items"] == []
    wallets_after = (await client.get("/api/v1/wallets", headers=headers)).json()
    assert sorted(w["type"] for w in wallets_after) == ["bank", "cash", "credit_card", "upi"]
    assert len((await client.get("/api/v1/goals", headers=headers)).json()) == 2


async def test_reset_and_purge_never_touch_other_users(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    backups: list[str],
) -> None:
    app, factory = test_app
    _use(app, _settings(registration_enabled=True))
    other = await _register(client, "other@example.com")
    wallet = (
        await client.post(
            "/api/v1/wallets",
            headers=other,
            json={"name": "Mine", "type": "bank", "opening_balance_minor": 1000},
        )
    ).json()

    settings = _demo_settings()
    _use(app, settings)
    await _seed(factory, settings)
    await _seed(factory, settings, confirmed=True)  # a reset

    wallets = (await client.get("/api/v1/wallets", headers=other)).json()
    assert [w["id"] for w in wallets] == [wallet["id"]]


async def test_regular_user_can_change_password_and_delete_account_isolated(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]], client: AsyncClient
) -> None:
    app, _ = test_app
    _use(app, _settings(registration_enabled=True))
    user_a = await _register(client, "a@example.com")
    user_b = await _register(client, "b@example.com")
    wallet_b = (
        await client.post("/api/v1/wallets", headers=user_b, json={"name": "B", "type": "cash"})
    ).json()
    await client.post("/api/v1/wallets", headers=user_a, json={"name": "A", "type": "cash"})

    bad = await client.post(
        "/api/v1/auth/change-password",
        headers=user_a,
        json={"current_password": "wrong-password", "new_password": "NewStrongPass456!"},
    )
    assert bad.status_code == 401
    ok = await client.post(
        "/api/v1/auth/change-password",
        headers=user_a,
        json={"current_password": "StrongPassword123!", "new_password": "NewStrongPass456!"},
    )
    assert ok.status_code == 200
    old_login = await client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": "StrongPassword123!"}
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": "NewStrongPass456!"}
    )
    assert new_login.status_code == 200

    deleted = await client.request(
        "DELETE", "/api/v1/auth/account", headers=user_a, json={"password": "NewStrongPass456!"}
    )
    assert deleted.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=user_a)).status_code == 401

    # User B is untouched by A's deletion.
    wallets_b = (await client.get("/api/v1/wallets", headers=user_b)).json()
    assert [w["id"] for w in wallets_b] == [wallet_b["id"]]


@pytest.mark.parametrize("password", ["short", ""])
async def test_demo_seed_requires_credentials(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]], password: str
) -> None:
    _, factory = test_app
    settings = _demo_settings(demo_user_password=SecretStr(password))
    async with factory() as session:
        with pytest.raises(Exception, match="DEMO_USER_PASSWORD"):
            await build_demo_service(session, settings).seed()
