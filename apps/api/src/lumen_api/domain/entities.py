from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

#: IANA timezone used for per-day rules (e.g. daily alert cap) when a user has none set.
DEFAULT_USER_TIMEZONE = "Asia/Kolkata"


class WalletType(StrEnum):
    CASH = "cash"
    BANK = "bank"
    UPI = "upi"
    CREDIT_CARD = "credit_card"
    SAVINGS = "savings"


class TransactionType(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"


class TransferDirection(StrEnum):
    INFLOW = "inflow"
    OUTFLOW = "outflow"


class TransactionSource(StrEnum):
    MANUAL = "manual"
    CSV = "csv"
    SIMULATOR = "simulator"


class BudgetPeriod(StrEnum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    YEARLY = "yearly"


class GoalStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    PAUSED = "paused"
    CANCELLED = "cancelled"


class RecurringFrequency(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    YEARLY = "yearly"


class ImportBatchStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class ModelVersionStatus(StrEnum):
    TRAINING = "training"
    STAGED = "staged"
    ACTIVE = "active"
    RETIRED = "retired"


@dataclass(slots=True)
class User:
    id: UUID
    email: str
    password_hash: str
    full_name: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    timezone: str = DEFAULT_USER_TIMEZONE
    #: Only a flagged account may be erased by the demo seed/reset (ADR-0016).
    is_demo: bool = False


@dataclass(slots=True)
class RefreshToken:
    id: UUID
    user_id: UUID
    token_hash: str
    family_id: UUID
    expires_at: datetime
    revoked_at: datetime | None
    replaced_by_id: UUID | None
    created_at: datetime


@dataclass(slots=True)
class Wallet:
    id: UUID
    user_id: UUID
    name: str
    type: WalletType
    currency: str
    opening_balance_minor: int
    credit_limit_minor: int | None
    is_archived: bool
    created_at: datetime
    updated_at: datetime
    allow_overdraft: bool = True
    account_last4: str | None = None


@dataclass(slots=True)
class WalletWithBalance:
    id: UUID
    user_id: UUID
    name: str
    type: WalletType
    currency: str
    opening_balance_minor: int
    credit_limit_minor: int | None
    is_archived: bool
    balance_minor: int
    available_credit_minor: int | None
    credit_utilization_percent: float | None
    created_at: datetime
    updated_at: datetime
    allow_overdraft: bool = True
    account_last4: str | None = None
    #: What can still be spent (None: a credit card without a limit).
    available_minor: int | None = 0
    outstanding_minor: int = 0
    over_limit_minor: int = 0
    is_overdrawn: bool = False
    #: Money in and out this month (the user's local month), transfers included.
    month_in_minor: int = 0
    month_out_minor: int = 0


@dataclass(frozen=True, slots=True)
class BalancePoint:
    day: date
    balance_minor: int


@dataclass(frozen=True, slots=True)
class WalletBalanceHistory:
    """End-of-day balances, oldest first, one per local calendar day."""

    wallet_id: UUID
    points: list[BalancePoint]


@dataclass(slots=True)
class Category:
    id: UUID
    user_id: UUID | None
    parent_id: UUID | None
    name: str
    is_system: bool
    icon: str | None
    colour: str | None
    created_at: datetime


@dataclass(slots=True)
class TransactionSplit:
    id: UUID
    user_id: UUID
    transaction_id: UUID
    category_id: UUID | None
    amount_minor: int
    note: str | None
    created_at: datetime


@dataclass(slots=True)
class TransactionSplitInput:
    category_id: UUID | None
    amount_minor: int
    note: str | None = None


@dataclass(slots=True)
class Transaction:
    id: UUID
    user_id: UUID
    wallet_id: UUID
    amount_minor: int
    type: TransactionType
    direction: TransferDirection | None
    category_id: UUID | None
    merchant_raw: str | None
    merchant_norm: str | None
    description: str | None
    occurred_at: datetime
    transfer_group_id: UUID | None
    source: TransactionSource
    import_batch_id: UUID | None
    row_hash: str | None
    created_at: datetime
    updated_at: datetime
    needs_review: bool = False
    tags: list[str] = field(default_factory=list)
    splits: list[TransactionSplit] = field(default_factory=list)
    #: Latest categoriser prediction for this transaction, attached by the service layer
    #: for read models. None when the transaction was never categorised (e.g. transfers).
    prediction: "MlPrediction | None" = None

    def signed_amount_minor(self) -> int:
        if self.type == TransactionType.INCOME:
            return self.amount_minor
        if self.type == TransactionType.EXPENSE:
            return -self.amount_minor
        if self.direction == TransferDirection.INFLOW:
            return self.amount_minor
        return -self.amount_minor


@dataclass(slots=True)
class TransactionFilter:
    start_date: datetime | None = None
    end_date: datetime | None = None
    wallet_id: UUID | None = None
    category_id: UUID | None = None
    type: TransactionType | None = None
    min_amount_minor: int | None = None
    max_amount_minor: int | None = None
    search: str | None = None
    tag: str | None = None


@dataclass(slots=True)
class TransactionPage:
    items: list[Transaction]
    next_cursor: str | None
    has_more: bool


@dataclass(slots=True)
class TransferPreview:
    from_wallet_id: UUID
    to_wallet_id: UUID
    amount_minor: int
    currency: str
    from_balance_before_minor: int
    from_balance_after_minor: int
    to_balance_before_minor: int
    to_balance_after_minor: int
    #: How much of the amount the source wallet does not have (0: fully covered).
    shortfall_minor: int = 0
    #: The source wallet is set to no-overdraft and this transfer would be refused.
    blocked: bool = False


@dataclass(slots=True)
class TransferResult:
    transfer_group_id: UUID
    outflow_transaction: Transaction
    inflow_transaction: Transaction
    from_balance_after_minor: int
    to_balance_after_minor: int
    net_worth_before_minor: int
    net_worth_after_minor: int


@dataclass(slots=True)
class Budget:
    id: UUID
    user_id: UUID
    category_id: UUID
    amount_minor: int
    period: BudgetPeriod
    start_date: date
    end_date: date | None
    rollover_enabled: bool
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class BudgetStatus:
    id: UUID
    user_id: UUID
    category_id: UUID
    category_name: str | None
    month: str
    amount_minor: int
    rollover_enabled: bool
    rollover_minor: int
    effective_amount_minor: int
    spent_minor: int
    remaining_minor: int
    percentage_used: float
    alert_level: str
    period: BudgetPeriod
    start_date: date
    end_date: date | None
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class Goal:
    id: UUID
    user_id: UUID
    name: str
    target_amount_minor: int
    target_date: date | None
    status: GoalStatus
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class GoalWithProgress:
    id: UUID
    user_id: UUID
    name: str
    target_amount_minor: int
    target_date: date | None
    status: GoalStatus
    current_amount_minor: int
    remaining_minor: int
    progress_percent: float
    contributions_count: int
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class GoalContribution:
    id: UUID
    user_id: UUID
    goal_id: UUID
    wallet_id: UUID | None
    amount_minor: int
    contributed_at: datetime
    note: str | None
    created_at: datetime


@dataclass(slots=True)
class Notification:
    id: UUID
    user_id: UUID
    type: str
    title: str
    body: str
    reference_key: str | None
    is_read: bool
    read_at: datetime | None
    created_at: datetime


@dataclass(slots=True)
class AnalyticsSummary:
    total_income_minor: int
    total_expense_minor: int
    net_savings_minor: int
    savings_rate_percent: float
    net_worth_minor: int
    assets_minor: int
    liabilities_minor: int


@dataclass(slots=True)
class CategoryBreakdownItem:
    category_id: UUID | None
    category_name: str
    total_amount_minor: int
    percentage: float


@dataclass(slots=True)
class MonthlyTrendItem:
    month: str
    income_minor: int
    expense_minor: int
    net_savings_minor: int


@dataclass(slots=True)
class DailyTotalsItem:
    """Income/expense totals for one calendar day in the user's timezone (transfers excluded)."""

    day: date
    income_minor: int
    expense_minor: int
    transaction_count: int
    top_merchant: str | None = None
    """Merchant with the largest expense total that day; None when there was no expense."""


class FlowNodeKind(StrEnum):
    INCOME = "income"
    WALLET = "wallet"
    EXPENSE = "expense"


@dataclass(slots=True)
class FlowEdgeTotal:
    """One aggregated ledger edge: income category → wallet, or wallet → expense category."""

    kind: FlowNodeKind  # INCOME (category → wallet) or EXPENSE (wallet → category)
    wallet_id: UUID
    wallet_name: str
    category_id: UUID | None
    category_name: str
    amount_minor: int


@dataclass(slots=True)
class FlowNode:
    id: str
    kind: FlowNodeKind
    label: str
    ref_id: UUID | None
    total_minor: int


@dataclass(slots=True)
class FlowLink:
    source: str
    target: str
    amount_minor: int


@dataclass(slots=True)
class MoneyFlows:
    """Sankey-ready flows: income categories → wallets → expense categories."""

    start_day: date
    end_day: date
    nodes: list[FlowNode]
    links: list[FlowLink]
    total_income_minor: int
    total_expense_minor: int


@dataclass(slots=True)
class ImportBatch:
    id: UUID
    user_id: UUID
    source: TransactionSource
    filename: str | None
    status: ImportBatchStatus
    total_rows: int
    imported_rows: int
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None
    #: Rows categorised so far (transfers count as processed: they are never categorised).
    processed_rows: int = 0


@dataclass(frozen=True, slots=True)
class PredictionWrite:
    """One categoriser result to persist for a transaction, plus how to classify it.

    ``apply_classification`` is False when the transaction already had a category (user-set or
    from a CSV column): the prediction is still logged but the transaction is left alone.
    """

    txn_id: UUID
    model_name: str
    model_version: str
    predicted_label: str
    confidence: float
    band: str
    margin: float | None
    is_ambiguous: bool
    unseen_score: float | None
    explanation: dict[str, object]
    apply_classification: bool
    category_id: UUID | None
    needs_review: bool
    merchant_norm: str | None


@dataclass(slots=True)
class IngestedTransactionInput:
    wallet_id: UUID
    amount_minor: int
    txn_type: TransactionType
    category_id: UUID | None
    merchant_raw: str | None
    merchant_norm: str | None
    description: str | None
    occurred_at: datetime
    source: TransactionSource
    import_batch_id: UUID
    row_hash: str
    tags: list[str] = field(default_factory=list)
    #: Set on both legs of a transfer, and only there.
    direction: TransferDirection | None = None
    transfer_group_id: UUID | None = None


@dataclass(slots=True)
class ModelVersion:
    id: UUID
    name: str
    version: str
    metrics: dict[str, object]
    artifact_path: str | None
    status: ModelVersionStatus
    created_at: datetime


@dataclass(slots=True)
class MlPrediction:
    id: UUID
    user_id: UUID
    txn_id: UUID
    model_name: str
    model_version: str
    predicted_label: str
    confidence: float
    band: str
    margin: float | None
    is_ambiguous: bool
    unseen_score: float | None
    explanation: dict[str, object]
    created_at: datetime


@dataclass(slots=True)
class MlFeedback:
    id: UUID
    user_id: UUID
    txn_id: UUID
    prediction_id: UUID
    merchant_norm: str | None
    description: str | None
    predicted_label: str
    user_label: str
    band: str
    created_at: datetime
    #: The category the answer applied; None on rows written before undo existed.
    category_id: UUID | None = None
    #: Set when the answer was undone; undone rows are kept for audit, never used for training.
    undone_at: datetime | None = None


class FeedbackUndoStatus(StrEnum):
    UNDONE = "undone"
    ALREADY_UNDONE = "already_undone"
    NOT_FOUND = "not_found"
    #: A later answer on the same transaction exists; undo that one first.
    SUPERSEDED = "superseded"
    #: Written before undo snapshots existed (migration 0006).
    NOT_UNDOABLE = "not_undoable"


@dataclass(slots=True)
class FeedbackUndoResult:
    status: FeedbackUndoStatus
    feedback: MlFeedback | None = None
    #: The transaction's state after the call.
    category_id: UUID | None = None
    needs_review: bool | None = None


@dataclass(slots=True)
class UserMerchantOverride:
    id: UUID
    user_id: UUID
    merchant_norm: str
    category_id: UUID
    category_name: str
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class UserSeenMerchant:
    id: UUID
    user_id: UUID
    merchant_norm: str
    first_seen_at: datetime
    last_seen_at: datetime


@dataclass(slots=True)
class MlReviewQueueItem:
    transaction_id: UUID
    prediction_id: UUID
    merchant_raw: str | None
    merchant_norm: str | None
    description: str | None
    amount_minor: int
    occurred_at: datetime
    predicted_label: str
    confidence: float
    margin: float | None
    band: str
    is_ambiguous: bool
    unseen_score: float | None
    uncertainty: float
    explanation: list[str]
    model_version: str


@dataclass(slots=True)
class Insight:
    id: UUID
    user_id: UUID
    txn_id: UUID | None
    type: str
    severity: str
    payload: dict[str, object]
    status: str
    created_at: datetime


@dataclass(slots=True)
class InsightFeedback:
    id: UUID
    user_id: UUID
    insight_id: UUID
    feedback: str
    anomaly_type: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class InsightFeedbackRecord:
    """Outcome of recording insight feedback.

    created=False means the request repeated the insight's latest answer: nothing new was written
    and the anomaly weight was not lowered again.
    """

    insight: Insight
    feedback: InsightFeedback
    weight_multiplier: float
    created: bool


@dataclass(slots=True)
class RecurringCandidateEntity:
    id: UUID
    user_id: UUID
    merchant_norm: str
    interval: str
    amount_minor: int
    annualised_cost_minor: int
    expected_next_date: date
    confidence: float
    is_variable: bool
    occurrence_count: int
    reason: str
    config_version: str
    status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ReplayLabelWrite:
    """Hidden true label of one replayed held-out row, linked to the transaction it became."""

    transaction_id: UUID
    row_key: str
    split: str
    source_dataset: str
    true_label: str


@dataclass(frozen=True, slots=True)
class ReplayAccuracyRow:
    """Online accuracy of the first prediction on replayed rows, per model version and band."""

    model_version: str
    band: str
    rows: int
    correct: int


@dataclass(slots=True)
class ReplayStream:
    user_id: UUID
    seed: int
    rows_per_minute: int
    total_rows: int
    cursor: int
    active: bool
    started_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class LoadedModelStatus:
    """Which categoriser this process serves and where it came from (reported at /health)."""

    source: str  # manifest | manifest_rejected | registry_table | default_path | rules_fallback
    model_name: str
    model_version: str
    registry_version: str | None = None
    artifact_sha256: str | None = None
    mlflow_run_id: str | None = None
    manifest_path: str | None = None
    error: str | None = None
    warning: str | None = None
    loaded_at: datetime | None = None
    metrics: dict[str, float] = field(default_factory=dict)
