"""Held-out dataset replay: hidden true labels and paced live-stream state.

``replay_labels`` stores the true label of each replayed transaction for online-accuracy
evaluation. It is user-scoped, cascades with the user and the transaction, and no product path
reads it. ``replay_streams`` keeps one paced live replay per user.

Revision ID: 0008_replay_labels
Revises: 0007_import_batch_progress
Create Date: 2026-12-12 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_replay_labels"
down_revision: str | None = "0007_import_batch_progress"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "replay_labels",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "transaction_id",
            sa.Uuid(),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("row_key", sa.String(length=32), nullable=False),
        sa.Column("split", sa.String(length=32), nullable=False),
        sa.Column("source_dataset", sa.String(length=64), nullable=False),
        sa.Column("true_label", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("transaction_id", name="uq_replay_labels_transaction"),
    )
    op.create_index("ix_replay_labels_user_created", "replay_labels", ["user_id", "created_at"])

    op.create_table(
        "replay_streams",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("rows_per_minute", sa.Integer(), nullable=False),
        sa.Column("total_rows", sa.Integer(), nullable=False),
        sa.Column("cursor", sa.Integer(), server_default="0", nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("cursor >= 0", name="ck_replay_streams_cursor"),
        sa.CheckConstraint("rows_per_minute > 0", name="ck_replay_streams_rate"),
    )


def downgrade() -> None:
    op.drop_table("replay_streams")
    op.drop_index("ix_replay_labels_user_created", table_name="replay_labels")
    op.drop_table("replay_labels")
