"""Initial schema and Indian system category tree seed.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-05 18:00:00.000000
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEED_NAMESPACE = uuid.UUID("7a4e8c12-9b3d-4f6a-8e21-5d9c3b7a1f04")

_SYSTEM_CATEGORIES: list[tuple[str, str, str, list[tuple[str, str, str]]]] = [
    (
        "Food & Dining",
        "utensils",
        "#EF4444",
        [
            ("Restaurants & Cafes", "coffee", "#F87171"),
            ("Street Food & Chai", "cup-soda", "#FB7185"),
            ("Food Delivery", "bike", "#DC2626"),
        ],
    ),
    (
        "Groceries",
        "shopping-basket",
        "#22C55E",
        [
            ("Supermarket & Kirana", "store", "#4ADE80"),
            ("Quick Commerce", "zap", "#16A34A"),
            ("Fruits & Vegetables", "apple", "#86EFAC"),
        ],
    ),
    (
        "Transport",
        "car",
        "#3B82F6",
        [
            ("Fuel", "fuel", "#60A5FA"),
            ("Metro & Bus", "train-front", "#2563EB"),
            ("Cab & Auto", "navigation", "#93C5FD"),
            ("Tolls & Parking", "parking-circle", "#1D4ED8"),
        ],
    ),
    (
        "Shopping",
        "shopping-bag",
        "#A855F7",
        [
            ("Clothing & Footwear", "shirt", "#C084FC"),
            ("Electronics", "smartphone", "#9333EA"),
            ("Home & Lifestyle", "lamp", "#D8B4FE"),
        ],
    ),
    (
        "Bills & Utilities",
        "receipt",
        "#F59E0B",
        [
            ("Electricity", "lightbulb", "#FBBF24"),
            ("Mobile & Broadband", "wifi", "#D97706"),
            ("Gas & Water", "droplets", "#FCD34D"),
            ("DTH & Subscriptions", "tv", "#B45309"),
        ],
    ),
    (
        "Rent",
        "home",
        "#EC4899",
        [
            ("House Rent", "key", "#F472B6"),
            ("Maintenance & Society", "building-2", "#DB2777"),
        ],
    ),
    (
        "Entertainment",
        "film",
        "#8B5CF6",
        [
            ("Movies & Events", "ticket", "#A78BFA"),
            ("OTT & Streaming", "play-circle", "#7C3AED"),
            ("Games & Hobbies", "gamepad-2", "#C4B5FD"),
        ],
    ),
    (
        "Health",
        "heart-pulse",
        "#10B981",
        [
            ("Pharmacy", "pill", "#34D399"),
            ("Doctor & Diagnostics", "stethoscope", "#059669"),
            ("Fitness & Gym", "dumbbell", "#6EE7B7"),
        ],
    ),
    (
        "Education",
        "graduation-cap",
        "#06B6D4",
        [
            ("Tuition & Courses", "book-open", "#22D3EE"),
            ("Books & Stationery", "pencil", "#0891B2"),
        ],
    ),
    (
        "Travel",
        "plane",
        "#0EA5E9",
        [
            ("Flights & Trains", "luggage", "#38BDF8"),
            ("Hotels & Stays", "bed", "#0284C7"),
            ("Holidays", "palm-tree", "#7DD3FC"),
        ],
    ),
    (
        "Investments",
        "trending-up",
        "#14B8A6",
        [
            ("Mutual Funds & SIP", "pie-chart", "#2DD4BF"),
            ("Stocks & Equity", "candlestick-chart", "#0D9488"),
            ("FD & RD", "landmark", "#5EEAD4"),
            ("PPF & NPS", "shield-check", "#0F766E"),
        ],
    ),
    (
        "Income",
        "wallet",
        "#16A34A",
        [
            ("Salary", "briefcase", "#22C55E"),
            ("Freelance & Business", "laptop", "#4ADE80"),
            ("Interest & Dividends", "percent", "#15803D"),
            ("Cashback & Refunds", "rotate-ccw", "#86EFAC"),
        ],
    ),
    (
        "Transfers",
        "arrow-left-right",
        "#64748B",
        [
            ("Self Transfer", "repeat", "#94A3B8"),
            ("UPI P2P", "send", "#475569"),
            ("Credit Card Payment", "credit-card", "#CBD5E1"),
        ],
    ),
    (
        "Others",
        "shapes",
        "#71717A",
        [
            ("Gifts & Donations", "gift", "#A1A1AA"),
            ("Miscellaneous", "more-horizontal", "#52525B"),
        ],
    ),
]


def _jsonb_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("family_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"], unique=False)
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"], unique=True)
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"], unique=False)

    op.create_table(
        "wallets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("opening_balance_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("credit_limit_minor", sa.BigInteger(), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "type IN ('cash', 'bank', 'upi', 'credit_card', 'savings')",
            name="ck_wallets_type",
        ),
        sa.CheckConstraint(
            "credit_limit_minor IS NULL OR credit_limit_minor >= 0",
            name="ck_wallets_credit_limit_non_negative",
        ),
    )
    op.create_index("ix_wallets_user_id", "wallets", ["user_id"], unique=False)

    op.create_table(
        "categories",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "parent_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("icon", sa.String(length=64), nullable=True),
        sa.Column("colour", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(is_system = true AND user_id IS NULL) OR (is_system = false AND user_id IS NOT NULL)",
            name="ck_categories_system_or_user_owned",
        ),
    )
    op.create_index("ix_categories_user_id", "categories", ["user_id"], unique=False)
    op.create_index("ix_categories_parent_id", "categories", ["parent_id"], unique=False)

    op.create_table(
        "import_batches",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("imported_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "source IN ('manual', 'csv', 'simulator')",
            name="ck_import_batches_source",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_import_batches_status",
        ),
        sa.CheckConstraint("total_rows >= 0", name="ck_import_batches_total_rows"),
        sa.CheckConstraint("imported_rows >= 0", name="ck_import_batches_imported_rows"),
    )
    op.create_index("ix_import_batches_user_id", "import_batches", ["user_id"], unique=False)

    op.create_table(
        "transactions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wallet_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("wallets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.String(length=24), nullable=False),
        sa.Column(
            "category_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("merchant_raw", sa.String(length=255), nullable=True),
        sa.Column("merchant_norm", sa.String(length=255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("transfer_group_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column(
            "import_batch_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("import_batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("row_hash", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_transactions_amount_positive"),
        sa.CheckConstraint(
            "type IN ('income', 'expense', 'transfer')", name="ck_transactions_type"
        ),
        sa.CheckConstraint(
            "source IN ('manual', 'csv', 'simulator')",
            name="ck_transactions_source",
        ),
        sa.UniqueConstraint("user_id", "row_hash", name="uq_transactions_user_row_hash"),
    )
    op.create_index("ix_transactions_wallet_id", "transactions", ["wallet_id"], unique=False)
    op.create_index(
        "ix_transactions_transfer_group_id", "transactions", ["transfer_group_id"], unique=False
    )
    op.create_index(
        "ix_transactions_user_occurred_at", "transactions", ["user_id", "occurred_at"], unique=False
    )
    op.create_index(
        "ix_transactions_user_category_id", "transactions", ["user_id", "category_id"], unique=False
    )

    op.create_table(
        "budgets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "category_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("period", sa.String(length=24), nullable=False, server_default="monthly"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_budgets_amount_positive"),
        sa.CheckConstraint("period IN ('weekly', 'monthly', 'yearly')", name="ck_budgets_period"),
    )
    op.create_index("ix_budgets_user_id", "budgets", ["user_id"], unique=False)
    op.create_index("ix_budgets_category_id", "budgets", ["category_id"], unique=False)

    op.create_table(
        "goals",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("target_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("target_amount_minor > 0", name="ck_goals_target_positive"),
        sa.CheckConstraint(
            "status IN ('active', 'completed', 'paused', 'cancelled')",
            name="ck_goals_status",
        ),
    )
    op.create_index("ix_goals_user_id", "goals", ["user_id"], unique=False)

    op.create_table(
        "goal_contributions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "goal_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("goals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wallet_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("wallets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("contributed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_goal_contributions_amount_positive"),
    )
    op.create_index(
        "ix_goal_contributions_user_id", "goal_contributions", ["user_id"], unique=False
    )
    op.create_index(
        "ix_goal_contributions_goal_id", "goal_contributions", ["goal_id"], unique=False
    )

    op.create_table(
        "recurring_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wallet_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("wallets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "category_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.String(length=24), nullable=False),
        sa.Column("frequency", sa.String(length=24), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_recurring_rules_amount_positive"),
        sa.CheckConstraint(
            "type IN ('income', 'expense', 'transfer')",
            name="ck_recurring_rules_type",
        ),
        sa.CheckConstraint(
            "frequency IN ('daily', 'weekly', 'monthly', 'yearly')",
            name="ck_recurring_rules_frequency",
        ),
    )
    op.create_index("ix_recurring_rules_user_id", "recurring_rules", ["user_id"], unique=False)

    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"], unique=False)

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(length=120), nullable=False),
        sa.Column("entity_type", sa.String(length=80), nullable=False),
        sa.Column("entity_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("metadata_json", _jsonb_type(), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_log_user_id", "audit_log", ["user_id"], unique=False)

    op.create_table(
        "model_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("metrics", _jsonb_type(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="staged"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("name", "version", name="uq_model_versions_name_version"),
        sa.CheckConstraint(
            "status IN ('training', 'staged', 'active', 'retired')",
            name="ck_model_versions_status",
        ),
    )

    op.create_table(
        "ml_predictions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "txn_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("predicted_label", sa.String(length=120), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("explanation", _jsonb_type(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_ml_predictions_confidence_range",
        ),
    )
    op.create_index("ix_ml_predictions_txn_id", "ml_predictions", ["txn_id"], unique=False)

    op.create_table(
        "ml_feedback",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "prediction_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("ml_predictions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_label", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ml_feedback_prediction_id", "ml_feedback", ["prediction_id"], unique=False)

    # Seed India-suited default system category tree
    categories_table = sa.table(
        "categories",
        sa.column("id", sa.Uuid(as_uuid=True)),
        sa.column("user_id", sa.Uuid(as_uuid=True)),
        sa.column("parent_id", sa.Uuid(as_uuid=True)),
        sa.column("name", sa.String),
        sa.column("is_system", sa.Boolean),
        sa.column("icon", sa.String),
        sa.column("colour", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )

    now = datetime.now(UTC)
    rows: list[dict[str, object]] = []
    for parent_name, parent_icon, parent_colour, children in _SYSTEM_CATEGORIES:
        parent_id = uuid.uuid5(_SEED_NAMESPACE, f"system:{parent_name}")
        rows.append(
            {
                "id": parent_id,
                "user_id": None,
                "parent_id": None,
                "name": parent_name,
                "is_system": True,
                "icon": parent_icon,
                "colour": parent_colour,
                "created_at": now,
            }
        )
        for child_name, child_icon, child_colour in children:
            child_id = uuid.uuid5(_SEED_NAMESPACE, f"system:{parent_name}:{child_name}")
            rows.append(
                {
                    "id": child_id,
                    "user_id": None,
                    "parent_id": parent_id,
                    "name": child_name,
                    "is_system": True,
                    "icon": child_icon,
                    "colour": child_colour,
                    "created_at": now,
                }
            )

    op.bulk_insert(categories_table, rows)


def downgrade() -> None:
    op.drop_table("ml_feedback")
    op.drop_table("ml_predictions")
    op.drop_table("model_versions")
    op.drop_table("audit_log")
    op.drop_table("notifications")
    op.drop_table("recurring_rules")
    op.drop_table("goal_contributions")
    op.drop_table("goals")
    op.drop_table("budgets")
    op.drop_table("transactions")
    op.drop_table("import_batches")
    op.drop_table("categories")
    op.drop_table("wallets")
    op.drop_table("refresh_tokens")
    op.drop_table("users")
