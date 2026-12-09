"""Add users.timezone (IANA name) for per-day rules such as the daily alert cap.

Revision ID: 0005_user_timezone
Revises: 0004_insights_and_recurring
Create Date: 2026-12-09 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_user_timezone"
down_revision: str | None = "0004_insights_and_recurring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "timezone",
            sa.String(length=64),
            nullable=False,
            server_default="Asia/Kolkata",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "timezone")
