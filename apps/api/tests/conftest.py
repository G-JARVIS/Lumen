import os

# Before any lumen_api import: the app refuses to start without a private JWT key elsewhere.
os.environ["APP_ENV"] = "test"

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import lumen_api.repositories.models  # noqa: F401
import lumen_api.services.factories as factories
from lumen_api.api.deps import get_rate_limiter
from lumen_api.core.config import Settings, get_settings
from lumen_api.core.database import Base, get_db_session
from lumen_api.main import create_app
from lumen_api.services.database_backup import BackupFile
from lumen_api.services.rate_limit import InMemoryRateLimiter


def _test_database_url() -> str:
    """SQLite in memory, or TEST_DATABASE_URL. The tests create and then DROP every table there."""
    url = os.environ.get("TEST_DATABASE_URL") or "sqlite+aiosqlite:///:memory:"
    if not url.startswith("sqlite") and not (make_url(url).database or "").endswith("_test"):
        raise RuntimeError("TEST_DATABASE_URL must name a database ending in _test: it is wiped.")
    return url


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if _test_database_url().startswith("postgresql"):
        return
    skip = pytest.mark.skip(reason="needs PostgreSQL (set TEST_DATABASE_URL)")
    for item in items:
        if item.get_closest_marker("postgres"):
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_forecast_broker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests that enable Celery must never reach for a real broker to refresh a forecast."""
    monkeypatch.setattr(factories, "_send_precompute_task", lambda _user_id, _countdown: None)


@pytest.fixture
async def test_app() -> AsyncIterator[tuple[FastAPI, async_sessionmaker[AsyncSession]]]:
    engine = create_async_engine(_test_database_url(), echo=False)

    if engine.dialect.name == "sqlite":

        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection: object, _connection_record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    limiter = InMemoryRateLimiter()
    test_settings = Settings(
        jwt_secret_key="test-secret-key-for-lumen-pytest-only-32chars",
        auth_rate_limit_requests=10,
        auth_rate_limit_window_seconds=60,
    )

    app = create_app()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_settings] = lambda: test_settings

    yield app, session_factory

    app.dependency_overrides.clear()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def client(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
) -> AsyncIterator[AsyncClient]:
    app, _ = test_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
def backups(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Replace pg_dump (the tests run on SQLite) and record each backup's reason."""
    taken: list[str] = []

    async def _fake(reason: str) -> BackupFile:
        taken.append(reason)
        return BackupFile(path=tmp_path / f"fake-{len(taken)}.dump", bytes=1)

    monkeypatch.setattr(factories, "build_database_backup", lambda _settings: _fake)
    return taken
