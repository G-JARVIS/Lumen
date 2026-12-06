"""Core finance domain extensions: direction, tags, splits, rollover, notification ref_key.

Revision ID: 0002_core_finance_domain
Revises: 0001_initial_schema
Create Date: 2026-12-05 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_core_finance_domain"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("direction", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_check_constraint(
        "ck_transactions_direction",
        "transactions",
        "direction IS NULL OR direction IN ('inflow', 'outflow')",
    )

    op.create_table(
        "transaction_tags",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "transaction_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tag", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("transaction_id", "tag", name="uq_transaction_tags_txn_tag"),
    )
    op.create_index("ix_transaction_tags_user_id", "transaction_tags", ["user_id"], unique=False)
    op.create_index(
        "ix_transaction_tags_transaction_id", "transaction_tags", ["transaction_id"], unique=False
    )
    op.create_index(
        "ix_transaction_tags_user_tag", "transaction_tags", ["user_id", "tag"], unique=False
    )

    op.create_table(
        "transaction_splits",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "transaction_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "category_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_transaction_splits_amount_positive"),
    )
    op.create_index(
        "ix_transaction_splits_user_id", "transaction_splits", ["user_id"], unique=False
    )
    op.create_index(
        "ix_transaction_splits_transaction_id",
        "transaction_splits",
        ["transaction_id"],
        unique=False,
    )

    op.add_column(
        "budgets",
        sa.Column("rollover_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_unique_constraint(
        "uq_budgets_user_cat_period_start",
        "budgets",
        ["user_id", "category_id", "period", "start_date"],
    )

    op.add_column(
        "notifications",
        sa.Column("reference_key", sa.String(length=160), nullable=True),
    )
    op.create_index(
        "ix_notifications_user_ref_key",
        "notifications",
        ["user_id", "reference_key"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_notifications_user_ref_key", table_name="notifications")
    op.drop_column("notifications", "reference_key")

    op.drop_constraint("uq_budgets_user_cat_period_start", "budgets", type_="unique")
    op.drop_column("budgets", "rollover_enabled")

    op.drop_index("ix_transaction_splits_transaction_id", table_name="transaction_splits")
    op.drop_index("ix_transaction_splits_user_id", table_name="transaction_splits")
    op.drop_table("transaction_splits")

    op.drop_index("ix_transaction_tags_user_tag", table_name="transaction_tags")
    op.drop_index("ix_transaction_tags_transaction_id", table_name="transaction_tags")
    op.drop_index("ix_transaction_tags_user_id", table_name="transaction_tags")
    op.drop_table("transaction_tags")

    op.drop_constraint("ck_transactions_direction", "transactions", type_="check")
    op.drop_column("transactions", "updated_at")
    op.drop_column("transactions", "direction")
