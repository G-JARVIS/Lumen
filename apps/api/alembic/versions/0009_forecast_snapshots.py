"""Precomputed spending forecasts (ADR-0015).

``forecast_snapshots`` holds one forecast run per user: daily P10/P50/P90 for the total and each
category, the forecaster version, the SHA-256 of the inputs it was computed from, and when. The
precompute task writes it; the forecast and budget-risk endpoints only read it.

Revision ID: 0009_forecast_snapshots
Revises: 0008_replay_labels
Create Date: 2026-12-12 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_forecast_snapshots"
down_revision: str | None = "0008_replay_labels"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "forecast_snapshots",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("model_version", sa.String(length=120), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("data_sufficiency", sa.String(length=16), nullable=False),
        sa.Column("history_days", sa.Integer(), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column(
            "payload",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("compute_ms", sa.Integer(), nullable=False),
        sa.CheckConstraint("horizon_days > 0", name="ck_forecast_snapshots_horizon"),
        sa.CheckConstraint("compute_ms >= 0", name="ck_forecast_snapshots_compute_ms"),
    )


def downgrade() -> None:
    op.drop_table("forecast_snapshots")
