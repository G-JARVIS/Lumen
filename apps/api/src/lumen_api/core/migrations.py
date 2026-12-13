"""The upgrade that ``docker compose up`` runs before the API and the worker start (ADR-0018 §6).

``python -m lumen_api.core.migrations``, from the directory with ``alembic.ini``. It only moves the
schema forward. PostgreSQL rolls back DDL, so a migration that tries to drop or rewrite stored data
is refused together with everything else in the same run. Such a migration has to be applied by
hand, after a backup (``make migrate``).

It is not a ``lumen_api.cli`` command because that module loads the ML code, which a migration does
not need.
"""

from __future__ import annotations

import asyncio
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.script.revision import RevisionError
from sqlalchemy import event
from sqlalchemy.engine import Connection, Engine

from lumen_api.core.config import get_settings
from lumen_api.core.database import create_isolated_session_factory
from lumen_api.domain.errors import ConflictError, DomainError

#: Dropping one of these loses no rows or values. Every other DROP is refused.
_HARMLESS_DROPS = (
    r"CONSTRAINT|INDEX|DEFAULT|NOT\s+NULL|TRIGGER|FUNCTION|VIEW|EXPRESSION|IDENTITY|RULE|POLICY"
)
_DESTRUCTIVE = re.compile(
    rf"\bDROP\s+(?!(?:{_HARMLESS_DROPS})\b)"
    r"|\bTRUNCATE\b"
    r"|\bDELETE\s+FROM\s+(?!alembic_version\b)"
    r"|\bALTER\s+COLUMN\s+\S+\s+(?:SET\s+DATA\s+)?TYPE\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class MigrationRun:
    before: str | None
    after: str | None
    applied: tuple[str, ...]


def is_destructive(statement: str) -> bool:
    """Whether a statement drops or rewrites stored data. A backfilling UPDATE is not detected."""
    return _DESTRUCTIVE.search(statement) is not None


def _refuse_destructive(_conn: object, _cursor: object, statement: str, *_context: object) -> None:
    if is_destructive(statement):
        raise ConflictError(
            code="DESTRUCTIVE_MIGRATION",
            message=(
                f"Refused, nothing was changed: {' '.join(statement.split())[:200]}. "
                "Back up the database, then apply it by hand with `make migrate`."
            ),
        )


async def _current_revision() -> str | None:
    def _read(connection: Connection) -> str | None:
        return MigrationContext.configure(connection).get_current_revision()

    engine, _ = create_isolated_session_factory()
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(_read)
    finally:
        await engine.dispose()


def _pending(scripts: ScriptDirectory, before: str | None) -> tuple[str, ...]:
    try:
        revisions = list(scripts.iterate_revisions("head", before or "base"))
    except RevisionError as exc:
        raise ConflictError(
            code="UNKNOWN_REVISION",
            message=(
                f"The database is at {before}, which this version of the code does not have. "
                "Nothing was changed. Check out the code that created it."
            ),
        ) from exc
    return tuple(script.revision for script in reversed(revisions))


def upgrade_database(config: Config, *, enabled: bool, say: Callable[[str], None]) -> MigrationRun:
    """Upgrade to the newest revision and report the revision before and after.

    With ``enabled`` false, it only reports what is pending.
    """
    before = asyncio.run(_current_revision())
    say(f"Database revision before: {before or 'none (no migration applied yet)'}")
    pending = _pending(ScriptDirectory.from_config(config), before)

    if not pending:
        say("Nothing to apply.")
    elif not enabled:
        say(f"AUTO_MIGRATE is off. Not applied: {', '.join(pending)}")
        say("Apply them with `make migrate`. The API may fail until then.")
    else:
        say(f"Applying {len(pending)}: {', '.join(pending)}")
        event.listen(Engine, "before_cursor_execute", _refuse_destructive)
        try:
            command.upgrade(config, "head")
        finally:
            event.remove(Engine, "before_cursor_execute", _refuse_destructive)

    after = asyncio.run(_current_revision())
    say(f"Database revision after: {after or 'none'}")
    return MigrationRun(before=before, after=after, applied=pending if enabled else ())


def main() -> None:
    def _say(message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    try:
        upgrade_database(Config("alembic.ini"), enabled=get_settings().auto_migrate, say=_say)
    except DomainError as exc:
        _say(f"{exc.code}: {exc.message}")
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
