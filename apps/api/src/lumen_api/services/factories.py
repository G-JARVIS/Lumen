from collections.abc import Callable
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.events import (
    BudgetChanged,
    TransactionCategorized,
    TransactionCreated,
    TransactionDeleted,
    TransactionUpdated,
)
from lumen_api.repositories.analytics_repo import SqlAlchemyAnalyticsRepository
from lumen_api.repositories.budget_repo import SqlAlchemyBudgetRepository
from lumen_api.repositories.category_repo import SqlAlchemyCategoryRepository
from lumen_api.repositories.goal_repo import SqlAlchemyGoalRepository
from lumen_api.repositories.import_batch_repo import SqlAlchemyImportBatchRepository
from lumen_api.repositories.insight_repo import (
    SqlAlchemyInsightRepository,
    SqlAlchemyRecurringRepository,
)
from lumen_api.repositories.ml_repo import SqlAlchemyMlRepository
from lumen_api.repositories.notification_repo import SqlAlchemyNotificationRepository
from lumen_api.repositories.replay_repo import SqlAlchemyReplayRepository
from lumen_api.repositories.transaction_repo import SqlAlchemyTransactionRepository
from lumen_api.repositories.user_repo import (
    SqlAlchemyRefreshTokenRepository,
    SqlAlchemyUserDataRepository,
    SqlAlchemyUserRepository,
)
from lumen_api.repositories.wallet_repo import SqlAlchemyWalletRepository
from lumen_api.services.analytics_service import AnalyticsService
from lumen_api.services.auth_service import AuthService
from lumen_api.services.budget_service import BudgetService
from lumen_api.services.category_service import CategoryService
from lumen_api.services.demo_service import DemoService
from lumen_api.services.event_bus import InProcessEventBus
from lumen_api.services.forecast_service import (
    ForecastCache,
    ForecastService,
    InMemoryForecastCache,
    RedisWithFallbackForecastCache,
)
from lumen_api.services.goal_service import GoalService
from lumen_api.services.import_processing_service import ImportBatchProcessor
from lumen_api.services.ingestion_service import IngestionService
from lumen_api.services.insight_service import InsightService
from lumen_api.services.ml_service import (
    LoadedCategorizerBundle,
    MlService,
    load_categorizer_bundle,
)
from lumen_api.services.notification_service import NotificationService
from lumen_api.services.replay_service import ReplayService
from lumen_api.services.transaction_service import TransactionService
from lumen_api.services.wallet_service import WalletService

_BUNDLE_CACHE: dict[tuple[str, str], LoadedCategorizerBundle] = {}
_FORECAST_CACHE: dict[str, ForecastCache] = {}


def clear_categorizer_cache() -> None:
    """Clear cached categorizer bundles (used after retraining or in tests)."""
    _BUNDLE_CACHE.clear()


def _get_forecast_cache(settings: Settings) -> ForecastCache:
    """Process-wide forecast cache: in-memory by default, Redis when CACHE_BACKEND=redis."""
    key = settings.redis_url if settings.cache_backend == "redis" else "memory"
    cached = _FORECAST_CACHE.get(key)
    if cached is not None:
        return cached
    cache: ForecastCache
    if settings.cache_backend == "redis":
        cache = RedisWithFallbackForecastCache(
            settings.redis_url,
            connect_timeout_seconds=settings.redis_connect_timeout_seconds,
            socket_timeout_seconds=settings.redis_socket_timeout_seconds,
            retry_after_seconds=settings.redis_retry_after_seconds,
        )
    else:
        cache = InMemoryForecastCache()
    _FORECAST_CACHE[key] = cache
    return cache


def build_forecast_service(
    session: AsyncSession,
    settings: Settings | None = None,
    *,
    cache: ForecastCache | None = None,
) -> ForecastService:
    """Construct ForecastService with Redis/fallback cache and repositories."""
    cfg = settings or get_settings()
    return ForecastService(
        analytics_repo=SqlAlchemyAnalyticsRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        budget_service=build_budget_service(session),
        cache=cache or _get_forecast_cache(cfg),
    )


def _get_or_load_categorizer_bundle(settings: Settings) -> LoadedCategorizerBundle:
    key = (settings.ml_model_name, settings.ml_model_artifact_path)
    cached = _BUNDLE_CACHE.get(key)
    if cached is not None:
        return cached
    bundle = load_categorizer_bundle(
        model_name=settings.ml_model_name,
        artifact_path=settings.ml_model_artifact_path,
    )
    _BUNDLE_CACHE[key] = bundle
    return bundle


async def warmup_categorizer_from_registry(
    session: AsyncSession, settings: Settings
) -> LoadedCategorizerBundle:
    """Load the active model version from the DB registry at startup (with fallback)."""
    ml_repo = SqlAlchemyMlRepository(session)
    active = await ml_repo.get_active_model_version(settings.ml_model_name)
    artifact_path = (
        active.artifact_path
        if active is not None and active.artifact_path
        else settings.ml_model_artifact_path
    )
    model_version = active.version if active is not None else "v3.0"
    bundle = load_categorizer_bundle(
        model_name=settings.ml_model_name,
        artifact_path=artifact_path,
        model_version=model_version,
    )
    _BUNDLE_CACHE[(settings.ml_model_name, settings.ml_model_artifact_path)] = bundle
    return bundle


def _celery_dispatch(user_id: UUID, transaction_id: UUID, force: bool = False) -> None:
    """New transactions: categorise THEN analyse insights (Celery chain, strictly ordered).

    Re-categorisation of an updated transaction (force=True) only re-categorises.
    """
    from celery import chain  # type: ignore[import-untyped]

    from lumen_api.workers.ml_tasks import (
        analyze_transaction_insights_task,
        categorize_transaction_task,
    )

    uid, tid = str(user_id), str(transaction_id)
    if force:
        categorize_transaction_task.delay(uid, tid, force=True)
        return
    chain(
        categorize_transaction_task.si(uid, tid, force=False),
        analyze_transaction_insights_task.si(uid, tid),
    ).apply_async()


def build_ml_service(
    session: AsyncSession,
    settings: Settings | None = None,
    *,
    categorizer_bundle: LoadedCategorizerBundle | None = None,
    async_dispatcher: Callable[..., None] | None = None,
    event_bus: InProcessEventBus | None = None,
) -> MlService:
    """Construct MlService with repository interfaces and active Categorizer bundle."""
    cfg = settings or get_settings()
    bundle = categorizer_bundle or _get_or_load_categorizer_bundle(cfg)
    dispatcher = async_dispatcher
    if dispatcher is None and cfg.ml_celery_enabled:
        dispatcher = _celery_dispatch
    return MlService(
        ml_repo=SqlAlchemyMlRepository(session),
        transaction_repo=SqlAlchemyTransactionRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        categorizer_bundle=bundle,
        thresholds_path=cfg.ml_thresholds_path,
        mapping_path=cfg.ml_mapping_path,
        async_dispatcher=dispatcher,
        event_bus=event_bus,
    )


def build_auth_service(session: AsyncSession, settings: Settings) -> AuthService:
    """Construct AuthService with SQLAlchemy repositories."""
    return AuthService(
        user_repo=SqlAlchemyUserRepository(session),
        refresh_token_repo=SqlAlchemyRefreshTokenRepository(session),
        settings=settings,
    )


def build_demo_service(session: AsyncSession, settings: Settings) -> DemoService:
    """Construct DemoService (seed and reset of the single demo account)."""
    return DemoService(
        settings=settings,
        user_repo=SqlAlchemyUserRepository(session),
        user_data_repo=SqlAlchemyUserDataRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        wallet_service=build_wallet_service(session),
        budget_service=build_budget_command_service(session, settings),
        goal_service=build_goal_service(session),
    )


def build_wallet_service(session: AsyncSession) -> WalletService:
    """Construct WalletService with SQLAlchemy repositories."""
    return WalletService(
        wallet_repo=SqlAlchemyWalletRepository(session),
        transaction_repo=SqlAlchemyTransactionRepository(session),
    )


def build_category_service(session: AsyncSession) -> CategoryService:
    """Construct CategoryService with SQLAlchemy repository."""
    return CategoryService(category_repo=SqlAlchemyCategoryRepository(session))


def build_budget_service(session: AsyncSession) -> BudgetService:
    """Construct BudgetService with SQLAlchemy repositories."""
    return BudgetService(
        budget_repo=SqlAlchemyBudgetRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        analytics_repo=SqlAlchemyAnalyticsRepository(session),
        notification_repo=SqlAlchemyNotificationRepository(session),
    )


def build_budget_command_service(
    session: AsyncSession, settings: Settings | None = None
) -> BudgetService:
    """BudgetService for the budgets API: writes publish BudgetChanged so the cached
    budget-risk forecast for that user is invalidated."""
    event_bus = InProcessEventBus()
    forecast_service = build_forecast_service(session, settings)
    event_bus.subscribe(BudgetChanged, forecast_service.handle_budget_changed)
    return BudgetService(
        budget_repo=SqlAlchemyBudgetRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        analytics_repo=SqlAlchemyAnalyticsRepository(session),
        notification_repo=SqlAlchemyNotificationRepository(session),
        event_bus=event_bus,
    )


def build_insight_service(
    session: AsyncSession,
    settings: Settings | None = None,
) -> InsightService:
    """Construct InsightService with repositories and Frugal Union + Recurring detectors."""
    _ = settings
    return InsightService(
        insight_repo=SqlAlchemyInsightRepository(session),
        recurring_repo=SqlAlchemyRecurringRepository(session),
        transaction_repo=SqlAlchemyTransactionRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        user_repo=SqlAlchemyUserRepository(session),
    )


def build_transaction_service(
    session: AsyncSession, settings: Settings | None = None
) -> TransactionService:
    """Construct TransactionService wired with the in-process domain event bus."""
    event_bus = InProcessEventBus()
    budget_service = build_budget_service(session)
    ml_service = build_ml_service(session, settings, event_bus=event_bus)
    forecast_service = build_forecast_service(session, settings)
    insight_service = build_insight_service(session, settings)
    event_bus.subscribe(TransactionCreated, budget_service.handle_transaction_event)
    event_bus.subscribe(TransactionCreated, ml_service.handle_transaction_created)
    event_bus.subscribe(TransactionCreated, forecast_service.handle_transaction_event)
    # Insight analysis needs the category: run it only after categorisation completes
    event_bus.subscribe(TransactionCategorized, insight_service.handle_transaction_categorized)
    event_bus.subscribe(TransactionUpdated, budget_service.handle_transaction_event)
    event_bus.subscribe(TransactionUpdated, ml_service.handle_transaction_updated)
    event_bus.subscribe(TransactionUpdated, forecast_service.handle_transaction_event)
    event_bus.subscribe(TransactionDeleted, budget_service.handle_transaction_event)
    event_bus.subscribe(TransactionDeleted, forecast_service.handle_transaction_event)

    return TransactionService(
        transaction_repo=SqlAlchemyTransactionRepository(session),
        wallet_repo=SqlAlchemyWalletRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        event_bus=event_bus,
        prediction_reader=SqlAlchemyMlRepository(session),
    )


def build_goal_service(session: AsyncSession) -> GoalService:
    """Construct GoalService with SQLAlchemy repositories."""
    return GoalService(
        goal_repo=SqlAlchemyGoalRepository(session),
        wallet_repo=SqlAlchemyWalletRepository(session),
    )


def build_analytics_service(session: AsyncSession) -> AnalyticsService:
    """Construct AnalyticsService with SQLAlchemy repository and WalletService."""
    return AnalyticsService(
        analytics_repo=SqlAlchemyAnalyticsRepository(session),
        wallet_service=build_wallet_service(session),
        user_repo=SqlAlchemyUserRepository(session),
    )


def build_notification_service(session: AsyncSession) -> NotificationService:
    """Construct NotificationService with SQLAlchemy repository."""
    return NotificationService(notification_repo=SqlAlchemyNotificationRepository(session))


def build_import_batch_processor(
    session: AsyncSession,
    settings: Settings | None = None,
    *,
    categorizer_bundle: LoadedCategorizerBundle | None = None,
) -> ImportBatchProcessor:
    """Chunked categorisation + once-per-batch analysis for an import batch."""
    cfg = settings or get_settings()
    return ImportBatchProcessor(
        import_batch_repo=SqlAlchemyImportBatchRepository(session),
        transaction_repo=SqlAlchemyTransactionRepository(session),
        # No dispatcher and no event bus: the processor drives categorisation itself.
        ml_service=build_ml_service(
            session, cfg, categorizer_bundle=categorizer_bundle, async_dispatcher=None
        ),
        insight_service=build_insight_service(session, cfg),
        budget_service=build_budget_service(session),
        forecast_service=build_forecast_service(session, cfg),
        chunk_size=cfg.import_chunk_size,
        lease_seconds=cfg.import_lease_seconds,
    )


def _celery_dispatch_import_batch(user_id: UUID, batch_id: UUID) -> None:
    from lumen_api.workers.import_tasks import process_import_batch_task

    process_import_batch_task.delay(str(user_id), str(batch_id))


def build_ingestion_service(
    session: AsyncSession, settings: Settings | None = None
) -> IngestionService:
    """Construct IngestionService: bulk insert, then batch processing (Celery, else inline)."""
    cfg = settings or get_settings()

    async def _inline(user_id: UUID, batch_id: UUID) -> object:
        processor = build_import_batch_processor(session, cfg)
        return await processor.process(
            user_id=user_id, batch_id=batch_id, owner=f"inline-{uuid4().hex[:12]}"
        )

    return IngestionService(
        transaction_repo=SqlAlchemyTransactionRepository(session),
        wallet_repo=SqlAlchemyWalletRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        import_batch_repo=SqlAlchemyImportBatchRepository(session),
        batch_dispatcher=_celery_dispatch_import_batch if cfg.ml_celery_enabled else None,
        inline_runner=_inline,
    )


def build_replay_service(session: AsyncSession, settings: Settings | None = None) -> ReplayService:
    """Construct ReplayService (held-out dataset replay for the demo account)."""
    cfg = settings or get_settings()
    return ReplayService(
        settings=cfg,
        ingestion_service=build_ingestion_service(session, cfg),
        replay_repo=SqlAlchemyReplayRepository(session),
    )
