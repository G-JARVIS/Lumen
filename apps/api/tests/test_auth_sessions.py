"""Auth rate-limit buckets, and what happens when a refresh token is used twice (ADR-0018)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.api.deps import get_rate_limiter
from lumen_api.core.config import Settings, get_settings
from lumen_api.repositories.models import RefreshTokenModel

TestApp = tuple[FastAPI, async_sessionmaker[AsyncSession]]
Connect = Callable[[str], AsyncClient]
COOKIE = "lumen_refresh_token"
PASSWORD = "StrongPass123!"


def _use_settings(app: FastAPI, **overrides: Any) -> None:
    settings = Settings(
        **{
            "jwt_secret_key": "test-secret-key-for-lumen-pytest-only-32chars",
            "auth_rate_limit_requests": 3,
            "auth_refresh_rate_limit_requests": 5,
            **overrides,
        }
    )
    app.dependency_overrides[get_settings] = lambda: settings


@pytest.fixture
async def connect(test_app: TestApp) -> AsyncIterator[Connect]:
    """Open a browser (its own cookies) at a given IP address. Limits: 3 attempts, 5 refreshes."""
    app, _ = test_app
    _use_settings(app)
    clients: list[AsyncClient] = []

    def _connect(ip: str) -> AsyncClient:
        transport = ASGITransport(app=app, client=(ip, 50000))
        clients.append(AsyncClient(transport=transport, base_url="http://test"))
        return clients[-1]

    yield _connect
    for client in clients:
        await client.aclose()


async def _register(client: AsyncClient, email: str) -> Response:
    return await client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})


async def _login(client: AsyncClient, email: str, password: str = "wrong-password") -> int:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    return res.status_code


async def _refresh(client: AsyncClient, token: str | None = None) -> Response:
    """Refresh with the browser's own cookie, or with exactly ``token``."""
    if token is None:
        return await client.post("/api/v1/auth/refresh")
    client.cookies.clear()
    return await client.post("/api/v1/auth/refresh", headers={"Cookie": f"{COOKIE}={token}"})


# --- Buckets --------------------------------------------------------------------------------------


async def test_login_is_limited_per_ip_across_usernames(connect: Connect) -> None:
    attacker = connect("10.0.0.1")
    codes = [await _login(attacker, f"user{i}@example.in") for i in range(4)]
    assert codes == [401, 401, 401, 429]
    assert await _login(connect("10.0.0.2"), "user9@example.in") == 401


async def test_login_is_limited_per_username_across_ips(connect: Connect) -> None:
    variants = ["victim@example.in", "Victim@Example.in", "VICTIM@example.in", "victim@example.in"]
    codes = [await _login(connect(f"10.0.1.{i}"), email) for i, email in enumerate(variants)]
    assert codes == [401, 401, 401, 429]
    assert await _login(connect("10.0.1.9"), "someone.else@example.in") == 401


async def test_register_is_limited_per_ip(connect: Connect) -> None:
    client = connect("10.0.2.1")
    codes = [(await _register(client, f"new{i}@example.in")).status_code for i in range(4)]
    assert codes == [201, 201, 201, 429]
    assert (await _register(connect("10.0.2.2"), "new9@example.in")).status_code == 201


async def test_register_is_limited_per_username_across_ips(connect: Connect) -> None:
    codes = [
        (await _register(connect(f"10.0.3.{i}"), "same@example.in")).status_code for i in range(4)
    ]
    assert codes == [201, 409, 409, 429]


async def test_register_and_login_do_not_share_a_bucket(connect: Connect) -> None:
    client = connect("10.0.4.1")
    for i in range(4):
        await _register(client, f"new{i}@example.in")
    assert await _login(client, "new0@example.in", PASSWORD) == 200


async def test_refresh_is_limited_per_session_and_survives_token_rotation(
    connect: Connect,
) -> None:
    laptop, phone = connect("10.0.5.1"), connect("10.0.5.1")  # one address, two sessions
    await _register(laptop, "a@example.in")
    await _register(phone, "b@example.in")
    codes = [(await _refresh(laptop)).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    assert (await _refresh(phone)).status_code == 200


async def test_refresh_and_login_do_not_use_up_each_other(connect: Connect) -> None:
    client = connect("10.0.6.1")
    await _register(client, "a@example.in")
    for _ in range(4):
        await _login(client, "a@example.in")  # the fourth is already refused
    assert [(await _refresh(client)).status_code for _ in range(6)] == [200] * 5 + [429]
    other = connect("10.0.6.2")
    assert (await _register(other, "b@example.in")).status_code == 201
    for _ in range(6):
        await _refresh(other)
    assert await _login(other, "b@example.in", PASSWORD) == 200


async def test_refresh_with_an_unknown_token_is_limited_per_ip(connect: Connect) -> None:
    client = connect("10.0.7.1")
    codes = [(await _refresh(client, token=f"made-up-{i}")).status_code for i in range(6)]
    assert codes == [401] * 5 + [429]
    assert (await _refresh(connect("10.0.7.2"), token="made-up")).status_code == 401


async def test_password_checks_are_limited_per_user(connect: Connect) -> None:
    client = connect("10.0.8.1")
    token = (await _register(client, "a@example.in")).json()["access_token"]
    codes = [
        (
            await client.post(
                "/api/v1/auth/change-password",
                headers={"Authorization": f"Bearer {token}"},
                json={"current_password": "wrong-password", "new_password": "AnotherPass123!"},
            )
        ).status_code
        for _ in range(4)
    ]
    assert codes == [401, 401, 401, 429]


async def test_rate_limit_keys_hold_no_email_address(test_app: TestApp, connect: Connect) -> None:
    app, _ = test_app
    await _login(connect("10.0.9.1"), "private.person@example.in")
    keys = list(app.dependency_overrides[get_rate_limiter]()._hits)
    assert len(keys) == 2
    assert not [k for k in keys if "private" in k or "@" in k]


# --- No cookie ------------------------------------------------------------------------------------


async def test_refresh_without_a_cookie_is_204_and_never_limited(connect: Connect) -> None:
    visitor = connect("10.0.10.1")
    responses = [await _refresh(visitor) for _ in range(8)]
    assert {r.status_code for r in responses} == {204}
    assert responses[0].content == b""


# --- Using a refresh token twice ------------------------------------------------------------------


async def _age_revocations(test_app: TestApp, seconds: int) -> None:
    async with test_app[1]() as session:
        await session.execute(
            update(RefreshTokenModel)
            .where(RefreshTokenModel.revoked_at.is_not(None))
            .values(revoked_at=datetime.now(UTC) - timedelta(seconds=seconds))
        )
        await session.commit()


async def _live_tokens(test_app: TestApp) -> int:
    async with test_app[1]() as session:
        rows = await session.execute(
            select(RefreshTokenModel.id).where(RefreshTokenModel.revoked_at.is_(None))
        )
        return len(rows.all())


async def test_a_reload_that_lost_the_new_cookie_keeps_the_session(connect: Connect) -> None:
    client = connect("10.1.0.1")
    old = (await _register(client, "a@example.in")).cookies[COOKIE]
    lost = (await _refresh(client, token=old)).cookies[COOKIE]
    again = await _refresh(client, token=old)
    assert again.status_code == 200
    assert again.cookies[COOKIE] not in (old, lost)
    assert (await _refresh(client, token=again.cookies[COOKIE])).status_code == 200


async def test_reuse_after_the_grace_period_ends_the_session(
    test_app: TestApp, connect: Connect
) -> None:
    client = connect("10.1.0.2")
    old = (await _register(client, "a@example.in")).cookies[COOKIE]
    new = (await _refresh(client, token=old)).cookies[COOKIE]
    await _age_revocations(test_app, seconds=11)
    reused = await _refresh(client, token=old)
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "AUTH_REFRESH_REUSED"
    assert (await _refresh(client, token=new)).status_code == 401
    assert await _live_tokens(test_app) == 0


async def test_repeating_a_refresh_does_not_extend_the_grace_period(
    test_app: TestApp, connect: Connect
) -> None:
    client = connect("10.1.0.3")
    old = (await _register(client, "a@example.in")).cookies[COOKIE]
    await _refresh(client, token=old)
    await _age_revocations(test_app, seconds=8)
    assert (await _refresh(client, token=old)).status_code == 200
    async with test_app[1]() as session:
        revoked_at = (
            await session.execute(
                select(RefreshTokenModel.revoked_at).where(
                    RefreshTokenModel.revoked_at.is_not(None)
                )
            )
        ).scalar_one()
    assert revoked_at is not None
    age = datetime.now(UTC) - revoked_at.replace(tzinfo=UTC)
    assert age >= timedelta(seconds=8)


async def test_logout_ends_every_token_of_the_session_even_within_the_grace_period(
    test_app: TestApp, connect: Connect
) -> None:
    client = connect("10.1.0.4")
    old = (await _register(client, "a@example.in")).cookies[COOKIE]
    lost = (await _refresh(client, token=old)).cookies[COOKIE]
    current = (await _refresh(client, token=old)).cookies[COOKIE]
    client.cookies.clear()
    res = await client.post("/api/v1/auth/logout", headers={"Cookie": f"{COOKIE}={current}"})
    assert res.status_code == 200
    assert await _live_tokens(test_app) == 0
    assert [(await _refresh(client, token=t)).status_code for t in (old, lost, current)] == [
        401
    ] * 3


async def test_a_password_change_ends_the_grace_period(connect: Connect) -> None:
    client = connect("10.1.0.5")
    registered = await _register(client, "a@example.in")
    old = registered.cookies[COOKIE]
    access = (await _refresh(client, token=old)).json()["access_token"]
    changed = await client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {access}"},
        json={"current_password": PASSWORD, "new_password": "AnotherPass123!"},
    )
    assert changed.status_code == 200
    assert (await _refresh(client, token=old)).status_code == 401
