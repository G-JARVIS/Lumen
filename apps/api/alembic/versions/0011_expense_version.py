"""Version token of each user's expense data (ADR-0015 amendment).

``users.expense_version`` gets a new random UUID in the same transaction as any write to the
user's ``transactions`` or ``transaction_splits``, the only two tables a forecast is computed
from. Forecast reads use it to look up the input hash instead of recomputing it.

Triggers rather than application code: every writer is covered, including cascades, bulk updates
and psql, so none can be forgotten. A random token rather than a counter: restoring a backup would
rewind a counter to values that Redis may already hold for other data.

Revision ID: 0011_expense_version
Revises: 0010_users_is_demo
Create Date: 2026-12-12 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_expense_version"
down_revision: str | None = "0010_users_is_demo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("transactions", "transaction_splits")
EVENTS = (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD"))


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "expense_version",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
    )
    op.execute("""
        CREATE FUNCTION renew_expense_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE users SET expense_version = gen_random_uuid()
            WHERE id IN (SELECT user_id FROM changed_rows);
            RETURN NULL;
        END $$
        """)
    for table in TABLES:
        for event, rows in EVENTS:
            op.execute(f"""
                CREATE TRIGGER trg_{table}_expense_version_{event.lower()}
                AFTER {event} ON {table} REFERENCING {rows} TABLE AS changed_rows
                FOR EACH STATEMENT EXECUTE FUNCTION renew_expense_version()
                """)


def downgrade() -> None:
    for table in TABLES:
        for event, _ in EVENTS:
            op.execute(f"DROP TRIGGER trg_{table}_expense_version_{event.lower()} ON {table}")
    op.execute("DROP FUNCTION renew_expense_version()")
    op.drop_column("users", "expense_version")
