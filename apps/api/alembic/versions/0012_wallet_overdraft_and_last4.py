"""Wallet settings: allow_overdraft and the last four digits of the account number.

``allow_overdraft`` defaults to true, so existing wallets behave as before: going below zero is a
warning, not an error. ``account_last4`` is display text typed by the user; the full number is
never asked for or stored.

Revision ID: 0012_wallet_overdraft_last4
Revises: 0011_expense_version
Create Date: 2026-12-13 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_wallet_overdraft_last4"
down_revision: str | None = "0011_expense_version"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "wallets",
        sa.Column("allow_overdraft", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.add_column("wallets", sa.Column("account_last4", sa.String(4), nullable=True))


def downgrade() -> None:
    op.drop_column("wallets", "account_last4")
    op.drop_column("wallets", "allow_overdraft")
