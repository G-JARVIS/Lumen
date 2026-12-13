"""The automatic upgrade of ``docker compose up`` (ADR-0018 §6)."""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from lumen_api.core.config import get_settings
from lumen_api.core.migrations import is_destructive, upgrade_database
from lumen_api.domain.errors import ConflictError

API_ROOT = Path(__file__).resolve().parents[1]
USER = (
    "INSERT INTO users (id, email, password_hash, created_at, updated_at) "
    "VALUES (gen_random_uuid(), 'a@b.c', 'x', now(), now())"
)

ADDS_THEN_DROPS = """
import sqlalchemy as sa
from alembic import op

revision = "9999_test"
down_revision = "{head}"


def upgrade() -> None:
    op.add_column("users", sa.Column("added_first", sa.Integer()))
    op.drop_column("users", "email")
"""


@pytest.mark.parametrize(
    "statement",
    [
        "DROP TABLE users",
        "drop table if exists users",
        "ALTER TABLE users DROP COLUMN email",
        "ALTER TABLE users DROP email",
        "DROP SCHEMA public CASCADE",
        "DROP TYPE mood",
        "TRUNCATE transactions",
        "DELETE FROM transactions WHERE amount_minor = 0",
        "ALTER TABLE wallets ALTER COLUMN name TYPE VARCHAR(4)",
        "ALTER TABLE wallets ALTER COLUMN name SET DATA TYPE VARCHAR(4)",
    ],
)
def test_statements_that_lose_data_are_destructive(statement: str) -> None:
    assert is_destructive(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE a (id INTEGER)",
        "ALTER TABLE users ADD COLUMN timezone VARCHAR(64) DEFAULT 'Asia/Kolkata' NOT NULL",
        "ALTER TABLE budgets DROP CONSTRAINT uq_budgets",
        "DROP INDEX ix_old",
        "ALTER TABLE users ALTER COLUMN timezone DROP NOT NULL",
        "CREATE TRIGGER t AFTER DELETE ON transactions REFERENCING OLD TABLE AS r",
        "UPDATE import_batches SET processed_rows = imported_rows",
        "DELETE FROM alembic_version WHERE version_num = '0001'",
    ],
)
def test_other_statements_are_allowed(statement: str) -> None:
    assert not is_destructive(statement)


async def _run_sql(*statements: str) -> list[object]:
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"])
    rows: list[object] = []
    async with engine.begin() as connection:
        for statement in statements:
            result = await connection.execute(text(statement))
            rows = list(result.scalars()) if result.returns_rows else []
    await engine.dispose()
    return rows


def _sql(*statements: str) -> list[object]:
    return asyncio.run(_run_sql(*statements))


@pytest.fixture
def empty_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    wipe = ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    _sql(*wipe)
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()
    _sql(*wipe)


def _config(scripts: Path = API_ROOT / "alembic") -> Config:
    config = Config()  # no ini file: it would reconfigure the logging of the whole test run
    config.set_main_option("script_location", str(scripts))
    return config


def _head() -> str:
    head = ScriptDirectory.from_config(_config()).get_current_head()
    assert head is not None
    return head


@pytest.mark.postgres
def test_every_migration_applies_to_an_empty_database_and_then_does_nothing(
    empty_database: None,
) -> None:
    said: list[str] = []
    first = upgrade_database(_config(), enabled=True, say=said.append)
    assert (first.before, first.after) == (None, _head())
    assert said[0] == "Database revision before: none (no migration applied yet)"
    assert said[-1] == f"Database revision after: {_head()}"

    _sql(USER)
    second = upgrade_database(_config(), enabled=True, say=said.append)
    assert (second.before, second.after, second.applied) == (_head(), _head(), ())
    assert _sql("SELECT email FROM users") == ["a@b.c"]


@pytest.mark.postgres
def test_the_migrated_audit_log_is_append_only(empty_database: None) -> None:
    upgrade_database(_config(), enabled=True, say=lambda _line: None)
    _sql(
        USER,
        "INSERT INTO audit_log (id, user_id, action, entity_type, metadata_json, created_at) "
        "SELECT gen_random_uuid(), id, 'demo.seeded', 'account', '{}', now() FROM users",
    )
    for statement in (
        "UPDATE audit_log SET action = 'nothing.happened'",
        "UPDATE audit_log SET user_id = NULL, action = 'nothing.happened'",
        "DELETE FROM audit_log",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            _sql(statement)
    _sql("DELETE FROM users")  # the account goes, its entry stays
    assert _sql("SELECT action FROM audit_log WHERE user_id IS NULL") == ["demo.seeded"]


@pytest.mark.postgres
def test_turned_off_it_reports_and_changes_nothing(empty_database: None) -> None:
    said: list[str] = []
    run = upgrade_database(_config(), enabled=False, say=said.append)
    assert (run.before, run.after, run.applied) == (None, None, ())
    assert _head() in said[1]
    assert _sql("SELECT tablename FROM pg_tables WHERE schemaname = 'public'") == []


@pytest.mark.postgres
def test_a_destructive_migration_is_refused_and_rolled_back(
    empty_database: None, tmp_path: Path
) -> None:
    upgrade_database(_config(), enabled=True, say=lambda _line: None)
    _sql(USER)
    scripts = tmp_path / "alembic"
    shutil.copytree(API_ROOT / "alembic", scripts, ignore=shutil.ignore_patterns("__pycache__"))
    (scripts / "versions" / "9999_test.py").write_text(
        ADDS_THEN_DROPS.format(head=_head()), encoding="utf-8"
    )

    with pytest.raises(ConflictError) as refused:
        upgrade_database(_config(scripts), enabled=True, say=lambda _line: None)

    assert refused.value.code == "DESTRUCTIVE_MIGRATION"
    assert "DROP COLUMN email" in refused.value.message
    assert _sql("SELECT email FROM users") == ["a@b.c"]
    assert _sql("SELECT version_num FROM alembic_version") == [_head()]
    added = "SELECT column_name FROM information_schema.columns WHERE column_name = 'added_first'"
    assert _sql(added) == []


@pytest.mark.postgres
def test_a_database_from_newer_code_is_left_alone(empty_database: None) -> None:
    upgrade_database(_config(), enabled=True, say=lambda _line: None)
    _sql("UPDATE alembic_version SET version_num = '9999_future'")
    with pytest.raises(ConflictError) as refused:
        upgrade_database(_config(), enabled=True, say=lambda _line: None)
    assert refused.value.code == "UNKNOWN_REVISION"
