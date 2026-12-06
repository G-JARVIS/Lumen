"""ML categorization tables, needs_review flag, overrides, and seen merchants.

Revision ID: 0003_ml_categorization
Revises: 0002_core_finance_domain
Create Date: 2026-12-06 12:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_ml_categorization"
down_revision: str | None = "0002_core_finance_domain"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column(
            "needs_review",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "model_versions",
        sa.Column("artifact_path", sa.String(length=512), nullable=True),
    )

    op.add_column(
        "ml_predictions",
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.add_column(
        "ml_predictions",
        sa.Column("band", sa.String(length=24), nullable=False, server_default="review"),
    )
    op.add_column(
        "ml_predictions",
        sa.Column("margin", sa.Numeric(precision=5, scale=4), nullable=True),
    )
    op.add_column(
        "ml_predictions",
        sa.Column(
            "is_ambiguous",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "ml_predictions",
        sa.Column("unseen_score", sa.Numeric(precision=5, scale=4), nullable=True),
    )
    op.create_index("ix_ml_predictions_user_id", "ml_predictions", ["user_id"], unique=False)
    op.create_check_constraint(
        "ck_ml_predictions_band",
        "ml_predictions",
        "band IN ('auto_apply', 'review', 'suggest_only')",
    )

    op.add_column(
        "ml_feedback",
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.add_column(
        "ml_feedback",
        sa.Column(
            "txn_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.add_column(
        "ml_feedback",
        sa.Column("merchant_norm", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "ml_feedback",
        sa.Column("description", sa.Text(), nullable=True),
    )
    op.add_column(
        "ml_feedback",
        sa.Column(
            "predicted_label", sa.String(length=120), nullable=False, server_default="Others"
        ),
    )
    op.add_column(
        "ml_feedback",
        sa.Column("band", sa.String(length=24), nullable=False, server_default="review"),
    )
    op.create_index("ix_ml_feedback_user_id", "ml_feedback", ["user_id"], unique=False)
    op.create_index("ix_ml_feedback_txn_id", "ml_feedback", ["txn_id"], unique=False)

    op.create_table(
        "user_merchant_overrides",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("merchant_norm", sa.String(length=255), nullable=False),
        sa.Column(
            "category_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("category_name", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "user_id",
            "merchant_norm",
            name="uq_user_merchant_overrides_user_merchant",
        ),
    )
    op.create_index(
        "ix_user_merchant_overrides_user_id",
        "user_merchant_overrides",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "user_seen_merchants",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("merchant_norm", sa.String(length=255), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "user_id",
            "merchant_norm",
            name="uq_user_seen_merchants_user_merchant",
        ),
    )
    op.create_index(
        "ix_user_seen_merchants_user_id",
        "user_seen_merchants",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_user_seen_merchants_user_id", table_name="user_seen_merchants")
    op.drop_table("user_seen_merchants")

    op.drop_index("ix_user_merchant_overrides_user_id", table_name="user_merchant_overrides")
    op.drop_table("user_merchant_overrides")

    op.drop_index("ix_ml_feedback_txn_id", table_name="ml_feedback")
    op.drop_index("ix_ml_feedback_user_id", table_name="ml_feedback")
    op.drop_column("ml_feedback", "band")
    op.drop_column("ml_feedback", "predicted_label")
    op.drop_column("ml_feedback", "description")
    op.drop_column("ml_feedback", "merchant_norm")
    op.drop_column("ml_feedback", "txn_id")
    op.drop_column("ml_feedback", "user_id")

    op.drop_constraint("ck_ml_predictions_band", "ml_predictions", type_="check")
    op.drop_index("ix_ml_predictions_user_id", table_name="ml_predictions")
    op.drop_column("ml_predictions", "unseen_score")
    op.drop_column("ml_predictions", "is_ambiguous")
    op.drop_column("ml_predictions", "margin")
    op.drop_column("ml_predictions", "band")
    op.drop_column("ml_predictions", "user_id")

    op.drop_column("model_versions", "artifact_path")
    op.drop_column("transactions", "needs_review")
