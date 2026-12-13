from collections.abc import Collection, Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from lumen_api.domain.audit import AuditEntry
from lumen_api.domain.entities import (
    Budget,
    BudgetPeriod,
    Category,
    CategoryBreakdownItem,
    FeedbackUndoResult,
    FlowEdgeTotal,
    Goal,
    GoalContribution,
    GoalStatus,
    ImportBatch,
    IngestedTransactionInput,
    Insight,
    InsightFeedback,
    InsightFeedbackRecord,
    MlFeedback,
    MlPrediction,
    MlReviewQueueItem,
    ModelVersion,
    MonthlyTrendItem,
    Notification,
    PredictionWrite,
    RecurringCandidateEntity,
    RefreshToken,
    ReplayAccuracyRow,
    ReplayLabelWrite,
    ReplayStream,
    Transaction,
    TransactionFilter,
    TransactionSource,
    TransactionSplitInput,
    TransactionType,
    User,
    UserMerchantOverride,
    UserSeenMerchant,
    Wallet,
    WalletType,
)
from lumen_api.domain.forecasting import ForecastSnapshot
from lumen_api.domain.model_monitoring import (
    DailyAccuracy,
    DriftPoint,
    DriftReport,
    MonitoringScope,
    PredictionSample,
)


class UserRepository(Protocol):
    async def get_by_id(self, user_id: UUID) -> User | None: ...

    async def get_by_email(self, email: str) -> User | None: ...

    async def create(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str | None,
        is_demo: bool = False,
    ) -> User: ...

    async def mark_demo(self, user_id: UUID) -> None: ...

    async def update_password_hash(self, user_id: UUID, password_hash: str) -> None: ...

    async def delete(self, user_id: UUID) -> None: ...


class UserDataRepository(Protocol):
    """Counts or removes every row a demo user owns, except the account, sessions and audit log."""

    async def count_user_data(self, user_id: UUID) -> dict[str, int]: ...

    async def purge_demo_data(self, user_id: UUID) -> dict[str, int]:
        """Delete the rows ``count_user_data`` counts. Refuses any user not flagged ``is_demo``."""
        ...


class RefreshTokenRepository(Protocol):
    async def create(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        family_id: UUID,
        expires_at: datetime,
    ) -> RefreshToken: ...

    async def get_by_token_hash(self, token_hash: str) -> RefreshToken | None: ...

    async def revoke(
        self,
        token_id: UUID,
        *,
        revoked_at: datetime,
        replaced_by_id: UUID | None = None,
    ) -> None: ...

    async def revoke_family(self, family_id: UUID, *, revoked_at: datetime) -> None: ...

    async def has_live_token(self, family_id: UUID, *, now: datetime) -> bool:
        """Whether the session still has a token that is neither revoked nor expired."""
        ...

    async def revoke_all_for_user(self, user_id: UUID, *, revoked_at: datetime) -> None: ...


class WalletRepository(Protocol):
    async def list_for_user(self, user_id: UUID) -> list[Wallet]: ...

    async def get_for_user(self, user_id: UUID, wallet_id: UUID) -> Wallet | None: ...

    async def lock_for_user(
        self, user_id: UUID, wallet_ids: Collection[UUID]
    ) -> dict[UUID, Wallet]:
        """Lock these wallets until the transaction ends, so that a balance read after this call
        still holds when the caller writes. Always locks in the same order, whatever order the ids
        come in. Wallets the user does not own are left out."""
        ...

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        name: str,
        wallet_type: WalletType,
        currency: str,
        opening_balance_minor: int,
        credit_limit_minor: int | None,
        allow_overdraft: bool = True,
        account_last4: str | None = None,
    ) -> Wallet: ...

    async def update_for_user(
        self,
        *,
        user_id: UUID,
        wallet_id: UUID,
        name: str | None = None,
        credit_limit_minor: int | None = None,
        clear_credit_limit: bool = False,
        is_archived: bool | None = None,
        allow_overdraft: bool | None = None,
        account_last4: str | None = None,
    ) -> Wallet | None: ...

    async def delete_for_user(self, user_id: UUID, wallet_id: UUID) -> bool: ...

    async def get_signed_ledger_sums(self, user_id: UUID) -> dict[UUID, int]: ...

    async def get_signed_ledger_sum(self, user_id: UUID, wallet_id: UUID) -> int: ...

    async def get_flows(
        self, user_id: UUID, *, start_utc: datetime, end_utc: datetime
    ) -> dict[UUID, tuple[int, int]]: ...

    async def list_signed_entries(
        self, user_id: UUID, *, start_utc: datetime, wallet_id: UUID | None = None
    ) -> list[tuple[UUID, datetime, int]]: ...


class CategoryRepository(Protocol):
    async def list_for_user(self, user_id: UUID) -> list[Category]: ...

    async def get_accessible(self, user_id: UUID, category_id: UUID) -> Category | None: ...

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        name: str,
        parent_id: UUID | None = None,
        icon: str | None = None,
        colour: str | None = None,
    ) -> Category: ...


class TransactionRepository(Protocol):
    async def list_for_user(
        self,
        *,
        user_id: UUID,
        filters: TransactionFilter,
        cursor_occurred_at: datetime | None = None,
        cursor_id: UUID | None = None,
        limit: int = 20,
    ) -> tuple[list[Transaction], bool]: ...

    async def get_for_user(self, user_id: UUID, transaction_id: UUID) -> Transaction | None: ...

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        wallet_id: UUID,
        amount_minor: int,
        txn_type: TransactionType,
        category_id: UUID | None,
        merchant_raw: str | None,
        merchant_norm: str | None,
        description: str | None,
        occurred_at: datetime,
        source: TransactionSource,
        tags: list[str],
        splits: list[TransactionSplitInput],
    ) -> Transaction: ...

    async def update_for_user(
        self,
        *,
        user_id: UUID,
        transaction_id: UUID,
        wallet_id: UUID | None = None,
        amount_minor: int | None = None,
        txn_type: TransactionType | None = None,
        category_id: UUID | None = None,
        clear_category: bool = False,
        merchant_raw: str | None = None,
        description: str | None = None,
        occurred_at: datetime | None = None,
        tags: list[str] | None = None,
        splits: list[TransactionSplitInput] | None = None,
    ) -> Transaction | None: ...

    async def delete_for_user(self, user_id: UUID, transaction_id: UUID) -> bool: ...

    async def delete_by_transfer_group(self, user_id: UUID, transfer_group_id: UUID) -> int: ...

    async def get_by_transfer_group(
        self, user_id: UUID, transfer_group_id: UUID
    ) -> list[Transaction]: ...

    async def create_transfer(
        self,
        *,
        user_id: UUID,
        from_wallet_id: UUID,
        to_wallet_id: UUID,
        amount_minor: int,
        occurred_at: datetime,
        description: str | None,
    ) -> tuple[UUID, Transaction, Transaction]: ...

    async def get_existing_row_hashes(
        self, user_id: UUID, row_hashes: Sequence[str]
    ) -> set[str]: ...

    async def list_for_import_batch(self, user_id: UUID, batch_id: UUID) -> list[Transaction]:
        """Every transaction an import batch created, oldest first."""
        ...

    async def create_many_for_user(
        self,
        *,
        user_id: UUID,
        items: Sequence[IngestedTransactionInput],
    ) -> list[Transaction]: ...


class BudgetRepository(Protocol):
    async def list_for_user(
        self, user_id: UUID, *, start_date: date | None = None
    ) -> list[Budget]: ...

    async def get_for_user(self, user_id: UUID, budget_id: UUID) -> Budget | None: ...

    async def get_for_user_category_month(
        self, user_id: UUID, category_id: UUID, start_date: date
    ) -> Budget | None: ...

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        category_id: UUID,
        amount_minor: int,
        period: BudgetPeriod,
        start_date: date,
        end_date: date | None,
        rollover_enabled: bool,
    ) -> Budget: ...

    async def update_for_user(
        self,
        *,
        user_id: UUID,
        budget_id: UUID,
        amount_minor: int | None = None,
        rollover_enabled: bool | None = None,
    ) -> Budget | None: ...

    async def delete_for_user(self, user_id: UUID, budget_id: UUID) -> bool: ...


class GoalRepository(Protocol):
    async def list_for_user(self, user_id: UUID) -> list[Goal]: ...

    async def get_for_user(self, user_id: UUID, goal_id: UUID) -> Goal | None: ...

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        name: str,
        target_amount_minor: int,
        target_date: date | None,
    ) -> Goal: ...

    async def update_for_user(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        name: str | None = None,
        target_amount_minor: int | None = None,
        target_date: date | None = None,
        clear_target_date: bool = False,
        status: GoalStatus | None = None,
    ) -> Goal | None: ...

    async def delete_for_user(self, user_id: UUID, goal_id: UUID) -> bool: ...

    async def list_contributions(self, user_id: UUID, goal_id: UUID) -> list[GoalContribution]: ...

    async def get_contribution_totals(self, user_id: UUID) -> dict[UUID, tuple[int, int]]: ...

    async def get_goal_contribution_total(
        self, user_id: UUID, goal_id: UUID
    ) -> tuple[int, int]: ...

    async def add_contribution(
        self,
        *,
        user_id: UUID,
        goal_id: UUID,
        wallet_id: UUID | None,
        amount_minor: int,
        contributed_at: datetime,
        note: str | None,
    ) -> GoalContribution: ...

    async def delete_contribution(
        self, user_id: UUID, goal_id: UUID, contribution_id: UUID
    ) -> bool: ...


class AuditRepository(Protocol):
    """Append-only: entries can be added and read, never changed or removed."""

    async def add(self, entry: AuditEntry) -> bool:
        """Store the entry; False when one with this id exists already."""
        ...

    async def list_entries(
        self,
        *,
        user_id: UUID | None,
        actions: Sequence[str],
        before: UUID | None,
        limit: int,
    ) -> list[AuditEntry]:
        """Newest first. ``user_id`` limits it to that account's entries and the models';
        ``before`` is the id of the last entry already read."""
        ...


class NotificationRepository(Protocol):
    async def list_for_user(self, user_id: UUID) -> list[Notification]: ...

    async def exists_by_reference_key(self, user_id: UUID, reference_key: str) -> bool: ...

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        notification_type: str,
        title: str,
        body: str,
        reference_key: str | None = None,
    ) -> Notification: ...

    async def mark_read(
        self, user_id: UUID, notification_id: UUID, *, read_at: datetime
    ) -> Notification | None: ...


class AnalyticsRepository(Protocol):
    async def get_income_expense_totals(
        self,
        user_id: UUID,
        *,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> tuple[int, int]: ...

    async def get_category_breakdown(
        self,
        user_id: UUID,
        *,
        txn_type: TransactionType,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> list[CategoryBreakdownItem]: ...

    async def get_monthly_trend(
        self,
        user_id: UUID,
        *,
        start_date: datetime,
        end_date: datetime,
    ) -> list[MonthlyTrendItem]: ...

    async def get_category_spent_for_range(
        self,
        user_id: UUID,
        *,
        category_id: UUID,
        start_date: datetime,
        end_date: datetime,
    ) -> int: ...

    async def get_daily_expense_series(
        self,
        user_id: UUID,
        *,
        start_date: datetime | None = None,
    ) -> tuple[list[tuple[date, int]], dict[UUID | None, list[tuple[date, int]]]]: ...

    async def list_income_expense_events(
        self,
        user_id: UUID,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[tuple[datetime, TransactionType, int, str | None]]:
        """(occurred_at, type, amount_minor, merchant) for income/expense in [start_utc, end_utc).

        merchant is merchant_norm, falling back to merchant_raw; None when both are blank.
        """
        ...

    async def get_flow_edge_totals(
        self,
        user_id: UUID,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[FlowEdgeTotal]:
        """Income (category → wallet) and split-aware expense (wallet → category) totals."""
        ...


class ImportBatchRepository(Protocol):
    async def create_for_user(
        self,
        *,
        user_id: UUID,
        source: TransactionSource,
        filename: str | None,
        total_rows: int,
    ) -> ImportBatch: ...

    async def mark_imported(
        self, *, user_id: UUID, batch_id: UUID, imported_rows: int
    ) -> ImportBatch | None: ...

    async def mark_completed(
        self,
        *,
        user_id: UUID,
        batch_id: UUID,
        completed_at: datetime,
        imported_rows: int | None = None,
        processed_rows: int | None = None,
    ) -> ImportBatch | None: ...

    async def try_claim(
        self,
        *,
        user_id: UUID,
        batch_id: UUID,
        owner: str,
        now: datetime,
        lease_until: datetime,
    ) -> bool:
        """Atomically take or renew the processing lease of an unfinished batch."""
        ...

    async def update_progress(
        self,
        *,
        user_id: UUID,
        batch_id: UUID,
        owner: str,
        processed_rows: int,
        lease_until: datetime,
    ) -> bool:
        """Record progress and extend the lease; False if the lease was lost."""
        ...

    async def list_unfinished(self, *, limit: int = 100) -> list[ImportBatch]:
        """System-wide, for the worker start-up sweep only."""
        ...

    async def mark_failed(
        self,
        *,
        user_id: UUID,
        batch_id: UUID,
        error_message: str,
        completed_at: datetime,
    ) -> ImportBatch | None: ...

    async def get_for_user(self, user_id: UUID, batch_id: UUID) -> ImportBatch | None: ...

    async def list_for_user(self, user_id: UUID, *, limit: int = 20) -> list[ImportBatch]: ...


class TransactionPredictionReader(Protocol):
    """Read-only access to the latest categoriser prediction per transaction."""

    async def get_latest_predictions_for_txns(
        self, user_id: UUID, txn_ids: Sequence[UUID]
    ) -> dict[UUID, MlPrediction]: ...


class MlRepository(Protocol):
    async def get_active_model_version(self, name: str) -> ModelVersion | None: ...

    async def promote_model_version(
        self,
        *,
        name: str,
        version: str,
        metrics: dict[str, object],
        artifact_path: str | None,
    ) -> ModelVersion: ...

    async def create_prediction(
        self,
        *,
        user_id: UUID,
        txn_id: UUID,
        model_name: str,
        model_version: str,
        predicted_label: str,
        confidence: float,
        band: str,
        margin: float | None,
        is_ambiguous: bool,
        unseen_score: float | None,
        explanation: dict[str, object],
    ) -> MlPrediction: ...

    async def save_predictions_bulk(
        self, *, user_id: UUID, writes: Sequence[PredictionWrite]
    ) -> list[MlPrediction]:
        """Insert predictions and apply classifications in one commit (user-scoped)."""
        ...

    async def list_predicted_txn_ids(self, user_id: UUID, txn_ids: Sequence[UUID]) -> set[UUID]:
        """Which of these transactions already have a prediction."""
        ...

    async def get_overrides_for_user(
        self, user_id: UUID, merchant_norms: Sequence[str]
    ) -> dict[str, UserMerchantOverride]: ...

    async def get_prediction_for_user(
        self, user_id: UUID, prediction_id: UUID
    ) -> MlPrediction | None: ...

    async def get_latest_prediction_for_txn(
        self, user_id: UUID, txn_id: UUID
    ) -> MlPrediction | None: ...

    async def get_latest_predictions_for_txns(
        self, user_id: UUID, txn_ids: Sequence[UUID]
    ) -> dict[UUID, MlPrediction]: ...

    async def create_feedback(
        self,
        *,
        user_id: UUID,
        txn_id: UUID,
        prediction_id: UUID,
        merchant_norm: str | None,
        description: str | None,
        predicted_label: str,
        user_label: str,
        band: str,
    ) -> MlFeedback: ...

    async def record_feedback(
        self,
        *,
        user_id: UUID,
        txn_id: UUID,
        prediction_id: UUID,
        category_id: UUID,
        category_name: str,
        merchant_norm: str | None,
        description: str | None,
        predicted_label: str,
        band: str,
    ) -> tuple[MlFeedback, bool] | None:
        """Apply an answer atomically; (feedback, created). None if not the user's transaction."""
        ...

    async def undo_feedback(self, *, user_id: UUID, feedback_id: UUID) -> FeedbackUndoResult:
        """Restore what one answer changed (user-scoped; latest answer per transaction only)."""
        ...

    async def list_all_feedback(self) -> list[MlFeedback]:
        """Active (not undone) answers: the retraining set."""
        ...

    async def list_feedback_for_user(self, user_id: UUID) -> list[MlFeedback]: ...

    async def first_prediction_band_counts(self, user_id: UUID) -> dict[str, int]: ...

    async def get_override_for_user(
        self, user_id: UUID, merchant_norm: str
    ) -> UserMerchantOverride | None: ...

    async def upsert_override_for_user(
        self,
        *,
        user_id: UUID,
        merchant_norm: str,
        category_id: UUID,
        category_name: str,
    ) -> UserMerchantOverride: ...

    async def list_seen_merchants_for_user(self, user_id: UUID) -> set[str]: ...

    async def mark_merchant_seen_for_user(
        self, user_id: UUID, merchant_norm: str
    ) -> UserSeenMerchant: ...

    async def set_transaction_classification(
        self,
        *,
        user_id: UUID,
        txn_id: UUID,
        category_id: UUID | None,
        needs_review: bool,
        merchant_norm: str | None = None,
    ) -> None: ...

    async def list_review_queue_for_user(
        self, user_id: UUID, *, limit: int = 20, offset: int = 0
    ) -> tuple[list[MlReviewQueueItem], int]: ...


class InsightRepository(Protocol):
    async def get_for_user(self, user_id: UUID, insight_id: UUID) -> Insight | None: ...

    async def exists_for_txn_type(self, user_id: UUID, txn_id: UUID, insight_type: str) -> bool: ...

    async def count_for_user_txn_window(
        self, user_id: UUID, start_utc: datetime, end_utc: datetime
    ) -> int:
        """Count a user's insights whose transaction occurred in [start_utc, end_utc)."""
        ...

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        txn_id: UUID | None,
        insight_type: str,
        severity: str,
        payload: dict[str, object],
        created_at: datetime | None = None,
    ) -> Insight: ...

    async def list_for_user(
        self,
        user_id: UUID,
        *,
        insight_type: str | None = None,
        status: str | None = None,
        severity: str | None = None,
        limit: int = 50,
    ) -> list[Insight]: ...

    async def update_status_for_user(
        self, user_id: UUID, insight_id: UUID, status: str
    ) -> Insight | None: ...

    async def create_feedback(
        self,
        *,
        user_id: UUID,
        insight_id: UUID,
        feedback: str,
        anomaly_type: str,
    ) -> InsightFeedback: ...

    async def get_anomaly_weight(self, user_id: UUID, anomaly_type: str) -> float: ...

    async def record_feedback(
        self,
        *,
        user_id: UUID,
        insight_id: UUID,
        feedback: str,
        status: str,
        anomaly_type: str,
        downweight_factor: float | None,
    ) -> InsightFeedbackRecord | None:
        """Atomically set the insight's status, store the answer and (optionally) lower the
        anomaly weight, under a row lock on the insight. A repeat of the latest answer is a no-op
        returning created=False. None when the insight does not belong to the user."""
        ...

    async def downweight_anomaly_type(
        self, user_id: UUID, anomaly_type: str, factor: float = 0.80
    ) -> float: ...


class RecurringRepository(Protocol):
    async def list_for_user(
        self, user_id: UUID, *, status: str | None = None
    ) -> list[RecurringCandidateEntity]: ...

    async def get_for_user(
        self, user_id: UUID, candidate_id: UUID
    ) -> RecurringCandidateEntity | None: ...

    async def get_by_merchant_for_user(
        self, user_id: UUID, merchant_norm: str
    ) -> RecurringCandidateEntity | None: ...

    async def upsert_detected_for_user(
        self,
        *,
        user_id: UUID,
        merchant_norm: str,
        interval: str,
        amount_minor: int,
        annualised_cost_minor: int,
        expected_next_date: date,
        confidence: float,
        is_variable: bool,
        occurrence_count: int,
        reason: str,
        config_version: str,
    ) -> RecurringCandidateEntity | None: ...

    async def update_status_for_user(
        self, user_id: UUID, candidate_id: UUID, status: str
    ) -> RecurringCandidateEntity | None: ...


class ReplayRepository(Protocol):
    """Hidden replay labels and live-stream state. Every method is scoped by ``user_id``."""

    async def add_labels(self, *, user_id: UUID, labels: Sequence[ReplayLabelWrite]) -> int: ...

    async def count_labels(self, user_id: UUID) -> int: ...

    async def accuracy_by_version_and_band(self, user_id: UUID) -> list[ReplayAccuracyRow]: ...

    async def get_stream(self, user_id: UUID) -> ReplayStream | None: ...

    async def save_stream(self, stream: ReplayStream) -> ReplayStream: ...

    async def advance_stream(
        self, *, user_id: UUID, expected_cursor: int, new_cursor: int, active: bool
    ) -> bool: ...


class MonitoringRepository(Protocol):
    """Rows behind Model Health. The scope names one account, or all of them (operators only)."""

    async def list_demo_account_ids(self) -> list[UUID]: ...

    async def list_samples(
        self, scope: MonitoringScope, *, model_version: str, since: date, until: date
    ) -> list[PredictionSample]:
        """First predictions by ``model_version`` on transactions dated ``since``..``until``."""
        ...

    async def list_daily_accuracy(self, scope: MonitoringScope) -> list[DailyAccuracy]:
        """First predictions on replayed rows, scored against their hidden labels."""
        ...

    async def replace_drift(
        self,
        scope: MonitoringScope,
        *,
        model_version: str,
        since: date,
        points: Sequence[DriftPoint],
        computed_at: datetime,
    ) -> None: ...

    async def get_drift(self, scope: MonitoringScope, *, model_version: str) -> DriftReport: ...


class ForecastSnapshotRepository(Protocol):
    """Precomputed forecasts (ADR-0015): one row per user. Every method is scoped by ``user_id``."""

    async def get(self, user_id: UUID) -> ForecastSnapshot | None: ...

    async def get_expense_version(self, user_id: UUID) -> UUID | None:
        """Token that changes with every write to the user's transactions or splits."""
        ...

    async def upsert(self, snapshot: ForecastSnapshot) -> None: ...
