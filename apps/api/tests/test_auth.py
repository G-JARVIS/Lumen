import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings, get_settings


async def _register_user(
    client: AsyncClient,
    *,
    email: str = "arjun@example.in",
    password: str = "StrongPass123!",
    full_name: str = "Arjun Mehta",
):
    return await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": full_name},
    )


@pytest.mark.asyncio
async def test_register_login_and_me_flow(client: AsyncClient) -> None:
    reg_res = await _register_user(client)
    assert reg_res.status_code == 201
    reg_data = reg_res.json()
    assert reg_data["token_type"] == "bearer"
    assert reg_data["access_token"]
    assert reg_data["user"]["email"] == "arjun@example.in"
    assert "lumen_refresh_token" in reg_res.cookies

    # Duplicate registration fails with consistent error format
    dup_res = await _register_user(client)
    assert dup_res.status_code == 409
    assert dup_res.json()["error"]["code"] == "AUTH_EMAIL_EXISTS"

    # Login succeeds
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": "arjun@example.in", "password": "StrongPass123!"},
    )
    assert login_res.status_code == 200
    access_token = login_res.json()["access_token"]

    # /me succeeds with bearer token
    me_res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "arjun@example.in"

    # /me fails without token
    unauth_res = await client.get("/api/v1/auth/me")
    assert unauth_res.status_code == 401
    assert unauth_res.json()["error"]["code"] == "AUTH_MISSING_TOKEN"


@pytest.mark.asyncio
async def test_login_invalid_credentials(client: AsyncClient) -> None:
    await _register_user(client)
    res = await client.post(
        "/api/v1/auth/login",
        json={"email": "arjun@example.in", "password": "WrongPassword!"},
    )
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"


@pytest.mark.asyncio
async def test_refresh_token_rotation_and_reuse_detection(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
) -> None:
    app, _ = test_app
    app.dependency_overrides[get_settings] = lambda: Settings(
        jwt_secret_key="test-secret-key-for-lumen-pytest-only-32chars",
        refresh_reuse_grace_seconds=0,  # test_auth_sessions.py covers the grace period
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        reg_res = await _register_user(ac)
        assert reg_res.status_code == 201
        old_refresh = reg_res.cookies.get("lumen_refresh_token")
        assert old_refresh is not None

        # Rotate token
        ref_res = await ac.post("/api/v1/auth/refresh")
        assert ref_res.status_code == 200
        new_refresh = ref_res.cookies.get("lumen_refresh_token")
        assert new_refresh is not None
        assert new_refresh != old_refresh

        # Replay old refresh token -> reuse detected, family revoked
        replay_res = await ac.post(
            "/api/v1/auth/refresh",
            cookies={"lumen_refresh_token": old_refresh},
        )
        assert replay_res.status_code == 401
        assert replay_res.json()["error"]["code"] == "AUTH_REFRESH_REUSED"

        # New refresh token in the same family is now also revoked
        after_replay_res = await ac.post(
            "/api/v1/auth/refresh",
            cookies={"lumen_refresh_token": new_refresh},
        )
        assert after_replay_res.status_code == 401


@pytest.mark.asyncio
async def test_logout_revokes_refresh_token(client: AsyncClient) -> None:
    reg_res = await _register_user(client)
    refresh_cookie = reg_res.cookies.get("lumen_refresh_token")
    assert refresh_cookie is not None

    logout_res = await client.post("/api/v1/auth/logout")
    assert logout_res.status_code == 200

    # Trying to use the old cookie after logout fails
    ref_res = await client.post(
        "/api/v1/auth/refresh",
        cookies={"lumen_refresh_token": refresh_cookie},
    )
    assert ref_res.status_code == 401


@pytest.mark.asyncio
async def test_auth_rate_limiting(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
) -> None:
    app, _ = test_app
    strict_settings = Settings(
        jwt_secret_key="test-secret-key-for-lumen-pytest-only-32chars",
        auth_rate_limit_requests=2,
        auth_rate_limit_window_seconds=60,
    )
    app.dependency_overrides[get_settings] = lambda: strict_settings

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        for _ in range(2):
            res = await ac.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.in", "password": "pw"},
            )
            assert res.status_code == 401

        limited_res = await ac.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.in", "password": "pw"},
        )
        assert limited_res.status_code == 429
        assert limited_res.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
