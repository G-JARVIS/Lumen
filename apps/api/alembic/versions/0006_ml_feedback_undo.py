"""Make category feedback reversible: store what it replaced, and when it was undone.

Each feedback row keeps a snapshot of the transaction and the per-user merchant state it changed,
so POST /ml/feedback/{id}/undo can put them back. Undone rows stay for audit but are excluded from
retraining. Rows written before this migration have no snapshot and cannot be undone.

Revision ID: 0006_ml_feedback_undo
Revises: 0005_user_timezone
Create Date: 2026-12-09 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_ml_feedback_undo"
down_revision: str | None = "0005_user_timezone"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    "category_id",
    "prev_category_id",
    "prev_needs_review",
    "prev_merchant_norm",
    "prev_override_category_id",
    "prev_override_category_name",
    "merchant_was_seen",
    "undone_at",
)


def upgrade() -> None:
    op.add_column("ml_feedback", sa.Column("category_id", sa.Uuid(), nullable=True))
    op.add_column("ml_feedback", sa.Column("prev_category_id", sa.Uuid(), nullable=True))
    op.add_column("ml_feedback", sa.Column("prev_needs_review", sa.Boolean(), nullable=True))
    op.add_column(
        "ml_feedback", sa.Column("prev_merchant_norm", sa.String(length=255), nullable=True)
    )
    op.add_column("ml_feedback", sa.Column("prev_override_category_id", sa.Uuid(), nullable=True))
    op.add_column(
        "ml_feedback",
        sa.Column("prev_override_category_name", sa.String(length=120), nullable=True),
    )
    op.add_column("ml_feedback", sa.Column("merchant_was_seen", sa.Boolean(), nullable=True))
    op.add_column("ml_feedback", sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_ml_feedback_user_txn_created", "ml_feedback", ["user_id", "txn_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_ml_feedback_user_txn_created", table_name="ml_feedback")
    for name in reversed(_COLUMNS):
        op.drop_column("ml_feedback", name)
