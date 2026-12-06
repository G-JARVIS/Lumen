"""Insights, insight feedback, anomaly preferences, and recurring candidates.

Revision ID: 0004_insights_and_recurring
Revises: 0003_ml_categorization
Create Date: 2026-12-06 19:25:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_insights_and_recurring"
down_revision: str | None = "0003_ml_categorization"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _jsonb_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "insights",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "txn_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="medium"),
        sa.Column("payload", _jsonb_type(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "txn_id", "type", name="uq_insights_user_txn_type"),
        sa.CheckConstraint("severity IN ('low', 'medium', 'high')", name="ck_insights_severity"),
        sa.CheckConstraint(
            "status IN ('open', 'correct', 'not_useful', 'dismissed')",
            name="ck_insights_status",
        ),
    )
    op.create_index("ix_insights_user_id", "insights", ["user_id"], unique=False)
    op.create_index("ix_insights_txn_id", "insights", ["txn_id"], unique=False)

    op.create_table(
        "insight_feedback",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "insight_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("insights.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("feedback", sa.String(length=24), nullable=False),
        sa.Column("anomaly_type", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "feedback IN ('correct', 'not_useful', 'dismiss')",
            name="ck_insight_feedback_value",
        ),
    )
    op.create_index("ix_insight_feedback_user_id", "insight_feedback", ["user_id"], unique=False)
    op.create_index(
        "ix_insight_feedback_insight_id", "insight_feedback", ["insight_id"], unique=False
    )

    op.create_table(
        "user_anomaly_preferences",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("anomaly_type", sa.String(length=64), nullable=False),
        sa.Column("dismiss_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "weight_multiplier",
            sa.Numeric(precision=5, scale=3),
            nullable=False,
            server_default="1.000",
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "anomaly_type", name="uq_user_anomaly_prefs_user_type"),
    )
    op.create_index(
        "ix_user_anomaly_preferences_user_id",
        "user_anomaly_preferences",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "recurring_candidates",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("merchant_norm", sa.String(length=255), nullable=False),
        sa.Column("interval", sa.String(length=24), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("annualised_cost_minor", sa.BigInteger(), nullable=False),
        sa.Column("expected_next_date", sa.Date(), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("is_variable", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False, server_default="1.0"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="detected"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "user_id", "merchant_norm", name="uq_recurring_candidates_user_merchant"
        ),
        sa.CheckConstraint(
            "interval IN ('weekly', 'monthly', 'quarterly', 'yearly')",
            name="ck_recurring_candidates_interval",
        ),
        sa.CheckConstraint(
            "status IN ('detected', 'confirmed', 'rejected')",
            name="ck_recurring_candidates_status",
        ),
    )
    op.create_index(
        "ix_recurring_candidates_user_id",
        "recurring_candidates",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_recurring_candidates_user_id", table_name="recurring_candidates")
    op.drop_table("recurring_candidates")

    op.drop_index("ix_user_anomaly_preferences_user_id", table_name="user_anomaly_preferences")
    op.drop_table("user_anomaly_preferences")

    op.drop_index("ix_insight_feedback_insight_id", table_name="insight_feedback")
    op.drop_index("ix_insight_feedback_user_id", table_name="insight_feedback")
    op.drop_table("insight_feedback")

    op.drop_index("ix_insights_txn_id", table_name="insights")
    op.drop_index("ix_insights_user_id", table_name="insights")
    op.drop_table("insights")
