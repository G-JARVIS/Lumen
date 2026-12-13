from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, EmailStr, Field, field_validator

from lumen_api.domain.entities import (
    BudgetPeriod,
    FlowNodeKind,
    GoalStatus,
    ImportBatchStatus,
    TransactionSource,
    TransactionType,
    TransferDirection,
    WalletType,
)


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | list[Any] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str | None
    is_active: bool
    created_at: datetime
    #: True for the shared demo account (password change and deletion are disabled).
    is_demo: bool = False


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class MessageResponse(BaseModel):
    message: str


class AuthConfigResponse(BaseModel):
    """Public sign-in options, so the UI can hide sign-up and offer "Enter demo"."""

    registration_enabled: bool
    demo_enabled: bool


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class DemoResetRequest(BaseModel):
    confirm: bool = Field(
        default=False,
        description=(
            "Must be true to delete the demo account's data. Otherwise the call answers 409 with "
            "the row counts it would remove."
        ),
    )


class DemoResetResponse(BaseModel):
    user_id: UUID
    created_user: bool
    purged_rows: dict[str, int]
    wallets: int
    budgets: int
    goals: int
    #: File name of the backup taken first; null when there was nothing to delete.
    backup_file: str | None


# --- Wallets & Transfers ---


class WalletCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: WalletType
    currency: str = Field(default="INR", min_length=3, max_length=3)
    opening_balance_minor: int = 0
    credit_limit_minor: int | None = Field(default=None, ge=0)
    allow_overdraft: bool = True
    account_last4: str | None = Field(
        default=None, pattern=r"^([0-9]{4})?$", description="Last four digits, for display only"
    )


class WalletUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    credit_limit_minor: int | None = Field(default=None, ge=0)
    clear_credit_limit: bool = False
    is_archived: bool | None = None
    allow_overdraft: bool | None = None
    account_last4: str | None = Field(
        default=None, pattern=r"^([0-9]{4})?$", description="Empty string clears it"
    )


class WalletResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    name: str
    type: WalletType
    currency: str
    opening_balance_minor: int
    credit_limit_minor: int | None
    is_archived: bool
    balance_minor: int
    available_credit_minor: int | None = None
    credit_utilization_percent: float | None = None
    allow_overdraft: bool
    account_last4: str | None
    available_minor: int | None = Field(
        description="What can still be spent; null for a credit card without a limit"
    )
    outstanding_minor: int = Field(description="Credit cards: the amount owed, else 0")
    over_limit_minor: int = Field(description="Credit cards: amount owed above the limit")
    is_overdrawn: bool = Field(description="A bank, savings, UPI or cash wallet below zero")
    month_in_minor: int = Field(description="Money in this month (user's timezone)")
    month_out_minor: int = Field(description="Money out this month (user's timezone)")
    created_at: datetime
    updated_at: datetime


class BalancePointResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    day: date
    balance_minor: int


class WalletBalanceHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    wallet_id: UUID
    points: list[BalancePointResponse] = Field(
        description="End-of-day balances, oldest first, one per day in the user's timezone"
    )


class TransferRequest(BaseModel):
    to_wallet_id: UUID
    amount_minor: int = Field(gt=0)
    occurred_at: datetime | None = None
    description: str | None = Field(default=None, max_length=500)


class TransferPreviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_wallet_id: UUID
    to_wallet_id: UUID
    amount_minor: int
    currency: str
    from_balance_before_minor: int
    from_balance_after_minor: int
    to_balance_before_minor: int
    to_balance_after_minor: int
    shortfall_minor: int = Field(
        description="How much of the amount the source wallet does not have (0: covered)"
    )
    blocked: bool = Field(
        description="The source wallet is set to no-overdraft, so the transfer would be refused"
    )


# --- Categories ---


class CategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parent_id: UUID | None = None
    icon: str | None = Field(default=None, max_length=64)
    colour: str | None = Field(default=None, max_length=32)


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None
    parent_id: UUID | None
    name: str
    is_system: bool
    icon: str | None
    colour: str | None
    created_at: datetime


# --- Transactions ---


class TransactionSplitRequest(BaseModel):
    category_id: UUID | None = None
    amount_minor: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=500)


class TransactionSplitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    category_id: UUID | None
    amount_minor: int
    note: str | None
    created_at: datetime


class TransactionCreateRequest(BaseModel):
    wallet_id: UUID
    amount_minor: int = Field(gt=0)
    type: TransactionType
    category_id: UUID | None = None
    merchant_raw: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    occurred_at: datetime | None = None
    source: TransactionSource = TransactionSource.MANUAL
    tags: list[str] = Field(default_factory=list, max_length=20)
    splits: list[TransactionSplitRequest] = Field(default_factory=list, max_length=50)


class TransactionUpdateRequest(BaseModel):
    wallet_id: UUID | None = None
    amount_minor: int | None = Field(default=None, gt=0)
    type: TransactionType | None = None
    category_id: UUID | None = None
    clear_category: bool = False
    merchant_raw: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    occurred_at: datetime | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    splits: list[TransactionSplitRequest] | None = Field(default=None, max_length=50)


class TransactionPredictionResponse(BaseModel):
    """Latest categoriser prediction for a transaction (the UI's AI contract)."""

    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    prediction_id: UUID = Field(validation_alias=AliasChoices("prediction_id", "id"))
    predicted_label: str
    confidence: float
    margin: float | None
    band: str = Field(description="auto_apply | review | suggest_only")
    is_ambiguous: bool
    unseen_score: float | None
    explanation: list[str] = Field(description="Top n-gram features behind the prediction")
    model_name: str
    model_version: str
    created_at: datetime

    @field_validator("explanation", mode="before")
    @classmethod
    def _top_features(cls, value: object) -> object:
        # Stored as {"top_features": [...], "source": ...}; expose the features only,
        # matching MlReviewQueueItemResponse.explanation.
        if isinstance(value, dict):
            features = value.get("top_features", [])
            return [str(f) for f in features] if isinstance(features, list) else []
        return value


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
    needs_review: bool = False
    tags: list[str]
    splits: list[TransactionSplitResponse]
    prediction: TransactionPredictionResponse | None = None
    created_at: datetime
    updated_at: datetime


class TransactionPageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[TransactionResponse]
    next_cursor: str | None
    has_more: bool


class TransferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transfer_group_id: UUID
    outflow_transaction: TransactionResponse
    inflow_transaction: TransactionResponse
    from_balance_after_minor: int
    to_balance_after_minor: int
    net_worth_before_minor: int
    net_worth_after_minor: int


# --- Budgets ---


class BudgetCreateRequest(BaseModel):
    category_id: UUID
    month: str = Field(pattern=r"^\d{4}-\d{2}$", description="Month in YYYY-MM format")
    amount_minor: int = Field(gt=0)
    rollover_enabled: bool = False


class BudgetUpdateRequest(BaseModel):
    amount_minor: int | None = Field(default=None, gt=0)
    rollover_enabled: bool | None = None


class BudgetStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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


# --- Goals ---


class GoalCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    target_amount_minor: int = Field(gt=0)
    target_date: date | None = None


class GoalUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    target_amount_minor: int | None = Field(default=None, gt=0)
    target_date: date | None = None
    clear_target_date: bool = False
    status: GoalStatus | None = None


class GoalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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


class GoalContributionCreateRequest(BaseModel):
    wallet_id: UUID | None = None
    amount_minor: int = Field(gt=0)
    contributed_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)


class GoalContributionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    goal_id: UUID
    wallet_id: UUID | None
    amount_minor: int
    contributed_at: datetime
    note: str | None
    created_at: datetime


# --- Analytics ---


class AnalyticsSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_income_minor: int
    total_expense_minor: int
    net_savings_minor: int
    savings_rate_percent: float
    net_worth_minor: int = Field(description="assets_minor - liabilities_minor")
    assets_minor: int = Field(description="Balances above zero, over wallets that are not archived")
    liabilities_minor: int = Field(
        description="Money owed: credit cards and overdrawn wallets that are not archived"
    )


class CategoryBreakdownItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category_id: UUID | None
    category_name: str
    total_amount_minor: int
    percentage: float


class MonthlyTrendItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    month: str
    income_minor: int
    expense_minor: int
    net_savings_minor: int


class DailyTotalsItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    day: date = Field(description="Calendar day in the user's timezone")
    income_minor: int
    expense_minor: int
    transaction_count: int
    top_merchant: str | None = Field(
        description=(
            "Merchant with the largest expense total that day (ties: alphabetical); "
            "null when there was no expense with a merchant"
        )
    )


class FlowNodeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: FlowNodeKind
    label: str
    ref_id: UUID | None = Field(description="Wallet or category id; null for Uncategorized")
    total_minor: int


class FlowLinkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: str
    target: str
    amount_minor: int


class MoneyFlowsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    start_day: date
    end_day: date
    nodes: list[FlowNodeResponse]
    links: list[FlowLinkResponse]
    total_income_minor: int
    total_expense_minor: int


# --- Notifications ---


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    type: str
    title: str
    body: str
    reference_key: str | None
    is_read: bool
    read_at: datetime | None
    created_at: datetime


# --- Ingestion & Demo ---


class CsvColumnMappingSchema(BaseModel):
    date_column: str = Field(min_length=1, max_length=120)
    description_column: str = Field(min_length=1, max_length=120)
    amount_column: str | None = Field(default=None, max_length=120)
    debit_column: str | None = Field(default=None, max_length=120)
    credit_column: str | None = Field(default=None, max_length=120)
    type_column: str | None = Field(default=None, max_length=120)
    merchant_column: str | None = Field(default=None, max_length=120)
    reference_column: str | None = Field(default=None, max_length=120)


class CsvUploadResponse(BaseModel):
    upload_id: UUID
    filename: str | None
    detected_delimiter: str
    detected_date_format: str
    headers: list[str]
    suggested_mapping: CsvColumnMappingSchema
    total_rows: int


class CsvPreviewRequest(BaseModel):
    upload_id: UUID | None = None
    csv_content: str | None = None
    wallet_id: UUID
    mapping: CsvColumnMappingSchema
    delimiter: str | None = Field(default=None, max_length=4)
    date_format: str | None = Field(default=None, max_length=40)


class CsvPreviewRowResponse(BaseModel):
    occurred_at: datetime
    amount_minor: int
    type: TransactionType
    merchant_raw: str | None
    merchant_norm: str | None
    description: str | None
    row_hash: str
    is_duplicate: bool


class CsvPreviewResponse(BaseModel):
    rows: list[CsvPreviewRowResponse]
    total_rows: int
    duplicate_count: int


class CsvConfirmRequest(BaseModel):
    upload_id: UUID | None = None
    csv_content: str | None = None
    filename: str | None = Field(default=None, max_length=255)
    wallet_id: UUID
    mapping: CsvColumnMappingSchema
    delimiter: str | None = Field(default=None, max_length=4)
    date_format: str | None = Field(default=None, max_length=40)


class ImportBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    source: TransactionSource
    filename: str | None
    status: ImportBatchStatus
    total_rows: int
    imported_rows: int
    processed_rows: int = 0
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None


class ImportBatchStatusResponse(BaseModel):
    """Progress of an import: rows are stored at once; categorisation and analysis follow."""

    id: UUID
    source: TransactionSource
    filename: str | None
    status: ImportBatchStatus
    total_rows: int = Field(description="Rows in the uploaded source, duplicates included.")
    imported_rows: int = Field(description="New rows stored (duplicates skipped).")
    processed_rows: int = Field(description="Imported rows categorised so far.")
    errors: list[str] = Field(default_factory=list)
    created_at: datetime
    completed_at: datetime | None


class IngestionResultResponse(BaseModel):
    batch: ImportBatchResponse
    total_rows: int
    imported_rows: int
    duplicates_skipped: int
    message: str


class SmsIngestRequest(BaseModel):
    wallet_id: UUID
    text: str = Field(min_length=5, max_length=1000)


#: ``balanced`` saves about 10-25% of its income; ``stretched`` overspends (overdrawn wallets).
#: The other three are the personas the ML evaluations use.
PERSONA_PATTERN = "^(balanced|stretched|student|salaried|freelancer)$"


class DemoSimulateRequest(BaseModel):
    days: int = Field(default=7, ge=1, le=365)
    persona: str = Field(default="balanced", pattern=PERSONA_PATTERN)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    start_date: date | None = None
    wallet_id: UUID | None = None


class ReplayRequest(BaseModel):
    days: int = Field(default=60, ge=1, le=365)
    persona: str = Field(default="balanced", pattern=PERSONA_PATTERN)
    start_date: date | None = None
    seed: int = Field(default=42, ge=0, le=2_147_483_647)


class ReplayRunResponse(BaseModel):
    batch: ImportBatchResponse | None
    total_rows: int
    imported_rows: int
    duplicates_skipped: int
    labels_stored: int
    provenance: str = "simulated timeline, replayed from held-out dataset rows"


class ReplayStreamStartRequest(BaseModel):
    rows_per_minute: int = Field(default=6, ge=1, le=600)
    seed: int = Field(default=7, ge=0, le=2_147_483_647)


class ReplayStreamResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seed: int
    rows_per_minute: int
    total_rows: int
    cursor: int
    active: bool
    started_at: datetime


class ReplayTickResponse(BaseModel):
    stream: ReplayStreamResponse | None
    ingested: int
    labels_stored: int
    batch_id: UUID | None


class ReplayAccuracyBand(BaseModel):
    model_version: str
    band: str
    rows: int
    correct: int
    accuracy: float | None


class ReplayAccuracyResponse(BaseModel):
    labelled_rows: int
    scored_rows: int
    bands: list[ReplayAccuracyBand]


# --- Model lifecycle ---


class EligibleMerchantResponse(BaseModel):
    merchant: str
    label: str
    corrections: int


class RetrainRequestResponse(BaseModel):
    task_id: str
    min_corrections: int
    min_merchants: int
    feedback_rows: int
    eligible_merchants: list[EligibleMerchantResponse]


class RollbackRequest(BaseModel):
    to_version: str | None = Field(default=None, max_length=32)


class TrainingTaskResponse(BaseModel):
    task_id: str
    state: str
    result: dict[str, Any] | None = None
    error: str | None = None


class LoadedModelInfo(BaseModel):
    source: str
    model_name: str
    model_version: str
    registry_version: str | None = None
    artifact_sha256: str | None = None
    mlflow_run_id: str | None = None
    error: str | None = None
    warning: str | None = None
    loaded_at: datetime | None = None
    metrics: dict[str, float] = Field(default_factory=dict)


class ModelHealthResponse(BaseModel):
    loaded: LoadedModelInfo
    min_corrections: int
    min_merchants: int
    eligible_merchants: list[EligibleMerchantResponse]
    corrections: int
    predictions_by_band: dict[str, int]
    correction_rate: float | None
    labelled_replay_rows: int
    online_accuracy: list[ReplayAccuracyBand]
    retrain_history: list[dict[str, Any]]


# --- ML Categorization & Active Learning ---


class MlCategorizeRequest(BaseModel):
    merchant_raw: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    amount_minor: int | None = Field(default=None, gt=0)
    type: Literal["income", "expense"] | None = Field(
        default=None,
        description=(
            "Direction of the transaction being entered. Income suggests only Income, Transfers, "
            "Investments or Others; expense never suggests Income. Omit for no restriction."
        ),
    )


class MlCategorizeResponse(BaseModel):
    merchant_norm: str | None
    predicted_label: str
    category_id: UUID | None
    confidence: float
    margin: float
    band: str
    needs_review: bool
    is_ambiguous: bool
    unseen_score: float
    model_name: str
    model_version: str
    explanation: list[str]
    source: str


class MlFeedbackRequest(BaseModel):
    transaction_id: UUID
    prediction_id: UUID | None = None
    category_id: UUID | None = None
    user_label: str | None = Field(default=None, min_length=1, max_length=120)


class MlFeedbackResponse(BaseModel):
    feedback_id: UUID
    transaction_id: UUID
    prediction_id: UUID
    user_label: str
    category_id: UUID
    merchant_norm: str | None
    override_saved: bool
    seen_merchant_saved: bool
    created: bool = Field(
        description=(
            "False when this answer was already the latest one for the transaction: the "
            "existing feedback is returned (HTTP 200) and nothing changes"
        )
    )


class MlFeedbackUndoResponse(BaseModel):
    feedback_id: UUID
    transaction_id: UUID
    category_id: UUID | None = Field(description="The transaction's category after the undo")
    needs_review: bool = Field(description="The transaction's review flag after the undo")
    undone_at: datetime


class MlReviewQueueItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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


class MlReviewQueueResponse(BaseModel):
    items: list[MlReviewQueueItemResponse]
    total: int


# --- ML Forecasting & Budget Risk ---


class ForecastDayResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    day: date
    point_minor: int
    p10_minor: int
    p50_minor: int
    p90_minor: int


class CategoryForecastResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category_id: UUID | None
    category_name: str
    total_point_minor: int
    total_p10_minor: int
    total_p50_minor: int
    total_p90_minor: int
    low_data_confidence: bool


class MlForecastResponse(BaseModel):
    horizon: int
    history_days: int
    low_data_confidence: bool
    model_name: str
    total_point_minor: int
    total_p10_minor: int
    total_p50_minor: int
    total_p90_minor: int
    daily: list[ForecastDayResponse]
    by_category: list[CategoryForecastResponse]
    cached: bool = Field(description="Served from the Redis cache.")
    status: Literal["ready", "stale", "computing"] = Field(
        description=(
            "ready: computed from your current transactions. stale: computed before your latest "
            "changes, a refresh is queued. computing: nothing stored yet, so a 28-day moving "
            "average is shown while the forecast is computed."
        )
    )
    data_sufficiency: Literal["none", "limited", "sufficient"] = Field(
        description="none: no expenses; limited: under 60 days of history; sufficient otherwise."
    )
    model_version: str
    input_hash: str = Field(description="SHA-256 of the expense history the forecast is from.")
    computed_at: datetime
    refresh_queued: bool = Field(
        description="A recompute was requested within the current debounce window."
    )


class BudgetRiskItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    budget_id: UUID
    category_id: UUID
    category_name: str | None
    month: str
    effective_budget_minor: int
    spent_so_far_minor: int
    remaining_days: int
    projected_p10_minor: int
    projected_p50_minor: int
    projected_p90_minor: int
    exceed_probability: float
    risk_level: str
    low_data_confidence: bool


class MlBudgetRiskResponse(BaseModel):
    month: str
    items: list[BudgetRiskItemResponse]
    cached: bool
    status: Literal["ready", "stale", "computing"]
    model_version: str
    input_hash: str
    computed_at: datetime
    refresh_queued: bool


# --- Insights & Recurring Detection ---


class InsightResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    txn_id: UUID | None
    type: str
    severity: str
    payload: dict[str, object]
    status: str
    created_at: datetime


class InsightFeedbackRequest(BaseModel):
    feedback: str = Field(pattern="^(correct|not_useful|dismiss)$")


class InsightFeedbackResponse(BaseModel):
    insight: InsightResponse
    feedback_id: UUID
    feedback: str
    updated_weight_multiplier: float
    created: bool = Field(
        description="False when this repeated the insight's latest answer and nothing was written."
    )


class RecurringCandidateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
