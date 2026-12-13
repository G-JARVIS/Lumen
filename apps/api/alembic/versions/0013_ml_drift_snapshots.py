"""Drift of the categoriser's inputs and outputs (ADR-0019).

``ml_drift_snapshots`` holds one row per feature, confidence band and window: the PSI against the
training reference, the PSI that sampling noise alone would reach, and the live histogram. A row
covers one account (``user_id``) or every account together (``user_id`` null, ``scope`` "all").
The monitoring task writes it; the Model Health endpoints read it. No transaction text is stored.

Revision ID: 0013_ml_drift_snapshots
Revises: 0012_wallet_overdraft_last4
Create Date: 2026-12-13 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_ml_drift_snapshots"
down_revision: str | None = "0012_wallet_overdraft_last4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ml_drift_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope", sa.String(length=36), nullable=False),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("feature", sa.String(length=24), nullable=False),
        sa.Column("band", sa.String(length=24), nullable=False),
        sa.Column("window_start", sa.Date(), nullable=False),
        sa.Column("window_end", sa.Date(), nullable=False),
        sa.Column("live_rows", sa.Integer(), nullable=False),
        sa.Column("reference_rows", sa.Integer(), nullable=False),
        sa.Column("psi", sa.Float(), nullable=False),
        sa.Column("noise_limit", sa.Float(), nullable=False),
        sa.Column("level", sa.String(length=24), nullable=False),
        sa.Column(
            "counts",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "scope",
            "model_version",
            "feature",
            "band",
            "window_end",
            name="uq_ml_drift_snapshots_point",
        ),
        sa.CheckConstraint("live_rows >= 0", name="ck_ml_drift_snapshots_live_rows"),
        sa.CheckConstraint("window_start <= window_end", name="ck_ml_drift_snapshots_window"),
    )
    op.create_index("ix_ml_drift_snapshots_user_id", "ml_drift_snapshots", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_ml_drift_snapshots_user_id", table_name="ml_drift_snapshots")
    op.drop_table("ml_drift_snapshots")
