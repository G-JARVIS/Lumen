"""Explicit demo flag on users (ADR-0016).

``is_demo`` marks the one kind of account that ``seed-demo`` and ``reset-demo`` may erase. Every
existing account starts as ``false``: the migration cannot know which account an operator considers
disposable, so an existing demo account is adopted explicitly with ``cli mark-demo``.

Revision ID: 0010_users_is_demo
Revises: 0009_forecast_snapshots
Create Date: 2026-12-12 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_users_is_demo"
down_revision: str | None = "0009_forecast_snapshots"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("is_demo", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "is_demo")
