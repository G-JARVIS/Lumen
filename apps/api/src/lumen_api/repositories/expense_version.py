"""Triggers that renew ``users.expense_version`` for schemas built with ``create_all`` (tests).

Deployed databases get them from migration 0011, which explains the design. These are the SQLite
equivalents, so the tests exercise the same guarantee: any write to a user's transactions or
splits, however it is issued, changes the token.
"""

from __future__ import annotations

from sqlalchemy import DDL, Table, event


def install_sqlite_triggers(*tables: Table) -> None:
    for table in tables:
        for action, row in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD")):
            ddl = DDL(  # type: ignore[no-untyped-call]
                f"CREATE TRIGGER trg_{table.name}_expense_version_{action.lower()} "
                f"AFTER {action} ON {table.name} BEGIN "
                "UPDATE users SET expense_version = lower(hex(randomblob(16))) "
                f"WHERE id = {row}.user_id; END"
            )
            event.listen(table, "after_create", ddl.execute_if(dialect="sqlite"))
