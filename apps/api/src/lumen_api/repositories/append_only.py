"""Triggers that refuse changes to a table, for schemas built with ``create_all`` (tests).

Deployed databases get the same guarantee from migration 0014.
"""

from __future__ import annotations

from sqlalchemy import DDL, Table, event


def install_sqlite_append_only(table: Table, *, may_become_null: str) -> None:
    """Refuse DELETE, and every UPDATE except the foreign key clearing ``may_become_null``."""
    unchanged = " AND ".join(
        f"NEW.{c.name} IS OLD.{c.name}" for c in table.columns if c.name != may_become_null
    )
    refuse = f"SELECT RAISE(ABORT, '{table.name} is append-only')"
    for action, when in (
        ("DELETE", ""),
        ("UPDATE", f"WHEN NOT (NEW.{may_become_null} IS NULL AND {unchanged}) "),
    ):
        ddl = DDL(  # type: ignore[no-untyped-call]
            f"CREATE TRIGGER trg_{table.name}_append_only_{action.lower()} "
            f"BEFORE {action} ON {table.name} {when}BEGIN {refuse}; END"
        )
        event.listen(table, "after_create", ddl.execute_if(dialect="sqlite"))
