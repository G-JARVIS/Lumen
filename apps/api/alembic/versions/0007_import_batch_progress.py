"""Async batch import: progress counter and a processing lease on import_batches.

Imports now insert rows and return; categorisation and analysis run afterwards in a worker.
``processed_rows`` reports progress for GET /imports/{id}. ``lease_owner`` / ``lease_expires_at``
make processing exclusive: only the lease holder writes, and a worker that dies mid-batch leaves a
lease that expires, after which another worker resumes the batch (rows that already have a
prediction are skipped, so nothing is written twice).

Revision ID: 0007_import_batch_progress
Revises: 0006_ml_feedback_undo
Create Date: 2026-12-10 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_import_batch_progress"
down_revision: str | None = "0006_ml_feedback_undo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "import_batches",
        sa.Column("processed_rows", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("import_batches", sa.Column("lease_owner", sa.String(length=64), nullable=True))
    op.add_column(
        "import_batches",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Batches finished before this migration were fully processed inline.
    op.execute(
        "UPDATE import_batches SET processed_rows = imported_rows WHERE status = 'completed'"
    )
    op.create_check_constraint(
        "ck_import_batches_processed_rows", "import_batches", "processed_rows >= 0"
    )
    op.create_index(
        "ix_transactions_user_import_batch", "transactions", ["user_id", "import_batch_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_user_import_batch", table_name="transactions")
    op.drop_constraint("ck_import_batches_processed_rows", "import_batches", type_="check")
    op.drop_column("import_batches", "lease_expires_at")
    op.drop_column("import_batches", "lease_owner")
    op.drop_column("import_batches", "processed_rows")
