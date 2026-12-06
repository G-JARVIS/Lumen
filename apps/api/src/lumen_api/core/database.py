from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from lumen_api.core.config import get_settings


class Base(DeclarativeBase):
    """Base class for SQLAlchemy ORM models."""


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    """Return a process-wide cached async SQLAlchemy engine."""
    settings = get_settings()
    return create_async_engine(
        settings.database_url,
        echo=False,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=10,
    )


def create_session_factory() -> async_sessionmaker[AsyncSession]:
    """Create an async SQLAlchemy session factory backed by the cached engine."""
    return async_sessionmaker(get_engine(), expire_on_commit=False)


def create_isolated_session_factory() -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create a disposable NullPool engine + session factory for short-lived Celery tasks."""
    settings = get_settings()
    engine = create_async_engine(
        settings.database_url,
        echo=False,
        poolclass=NullPool,
    )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Yield an async database session for repository injection."""
    session_factory = create_session_factory()
    async with session_factory() as session:
        yield session
