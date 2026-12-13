from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.entities import LoadedModelStatus
from lumen_api.domain.events import (
    BudgetChanged,
    TransactionCategorized,
    TransactionCreated,
    TransactionDeleted,
    TransactionUpdated,
)
from lumen_api.repositories.analytics_repo import SqlAlchemyAnalyticsRepository
from lumen_api.repositories.audit_repo import SqlAlchemyAuditRepository
from lumen_api.repositories.budget_repo import SqlAlchemyBudgetRepository
from lumen_api.repositories.category_repo import SqlAlchemyCategoryRepository
from lumen_api.repositories.forecast_snapshot_repo import SqlAlchemyForecastSnapshotRepository
from lumen_api.repositories.goal_repo import SqlAlchemyGoalRepository
from lumen_api.repositories.import_batch_repo import SqlAlchemyImportBatchRepository
from lumen_api.repositories.insight_repo import (
    SqlAlchemyInsightRepository,
    SqlAlchemyRecurringRepository,
)
from lumen_api.repositories.ml_repo import SqlAlchemyMlRepository
from lumen_api.repositories.monitoring_repo import SqlAlchemyMonitoringRepository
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
from lumen_api.services.audit_service import AuditTrail
from lumen_api.services.auth_service import AuthService
from lumen_api.services.budget_service import BudgetService
from lumen_api.services.category_service import CategoryService
from lumen_api.services.database_backup import DatabaseBackup, pg_dump_backup
from lumen_api.services.demo_service import DemoService
from lumen_api.services.event_bus import InProcessEventBus
from lumen_api.services.forecast_cache import (
    ForecastCache,
    InMemoryForecastCache,
    RedisWithFallbackForecastCache,
)
from lumen_api.services.forecast_precompute_service import ForecastPrecomputeService
from lumen_api.services.forecast_refresh import (
    DebouncedTaskRefresher,
    ForecastRefresher,
    InlineRefresher,
)
from lumen_api.services.forecast_service import ForecastService
from lumen_api.services.goal_service import GoalService
from lumen_api.services.import_processing_service import ImportBatchProcessor
from lumen_api.services.ingestion_service import IngestionService
from lumen_api.services.insight_service import InsightService
from lumen_api.services.ml_service import (
    LoadedCategorizerBundle,
    MlService,
    load_categorizer_bundle,
    repo_root,
    resolve_repo_path,
)
from lumen_api.services.model_catalog import CATEGORIZER, ModelCatalog
from lumen_api.services.model_lifecycle_service import (
    ModelLifecycleService,
    TaskStatusReader,
    TrainingDispatcher,
    TrainingTaskState,
)
from lumen_api.services.model_manifest import ManifestModelLoader
from lumen_api.services.model_monitoring_service import ModelMonitoringService
from lumen_api.services.notification_service import NotificationService
from lumen_api.services.replay_service import ReplayService
from lumen_api.services.transaction_service import TransactionService
from lumen_api.services.wallet_service import WalletService

_BUNDLE_CACHE: dict[tuple[str, str], LoadedCategorizerBundle] = {}
_FORECAST_CACHE: dict[str, ForecastCache] = {}


def clear_categorizer_cache() -> None:
    """Clear cached categorizer bundles (used after retraining or in tests)."""
    _BUNDLE_CACHE.clear()
    for loader in _MANIFEST_LOADERS.values():
        loader.reset()
    _MODEL_STATUS.clear()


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


_FORECASTER: list[Any] = []


def _forecaster() -> Any:
    """The fitting forecaster (LightGBM quantile), built once per process. Only the precompute
    service runs it; the read path uses its ``version`` string alone."""
    if not _FORECASTER:
        from ml.models.forecaster.lgbm_model import (  # type: ignore[import-not-found]
            LightGBMForecaster,
        )

        _FORECASTER.append(LightGBMForecaster())
    return _FORECASTER[0]


def forecast_model_version() -> str:
    return str(_forecaster().version)


def build_forecast_precompute_service(
    session: AsyncSession,
    settings: Settings | None = None,
    *,
    cache: ForecastCache | None = None,
) -> ForecastPrecomputeService:
    """The write side: fits and stores a user's forecast (Celery task, or inline in tests)."""
    cfg = settings or get_settings()
    return ForecastPrecomputeService(
        analytics_repo=SqlAlchemyAnalyticsRepository(session),
        snapshot_repo=SqlAlchemyForecastSnapshotRepository(session),
        cache=cache or _get_forecast_cache(cfg),
        forecaster=_forecaster(),
        model_version=forecast_model_version(),
        cache_ttl_seconds=cfg.forecast_cache_ttl_seconds,
    )


def _send_precompute_task(user_id: UUID, countdown_seconds: float) -> None:
    from lumen_api.workers.ml_tasks import precompute_forecast_task

    # Called from a thread with a bounded wait (DebouncedTaskRefresher).
    precompute_forecast_task.apply_async(
        args=[str(user_id)], countdown=countdown_seconds, retry=False
    )


def _forecast_refresher(
    session: AsyncSession, settings: Settings, cache: ForecastCache
) -> ForecastRefresher:
    mode = settings.forecast_refresh_mode
    if mode == "auto":
        mode = "celery" if settings.ml_celery_enabled else "inline"
    if mode == "celery":
        return DebouncedTaskRefresher(
            cache=cache,
            # Late-bound so tests can swap the sender for a recorder.
            send=lambda user_id, countdown: _send_precompute_task(user_id, countdown),
            window_seconds=settings.forecast_refresh_debounce_seconds,
        )

    async def _compute(user_id: UUID) -> object:
        service = build_forecast_precompute_service(session, settings, cache=cache)
        return await service.compute(user_id)

    return InlineRefresher(_compute)


def build_forecast_service(
    session: AsyncSession,
    settings: Settings | None = None,
    *,
    cache: ForecastCache | None = None,
) -> ForecastService:
    """The read side: serves stored forecasts and budget risk, and requests refreshes."""
    cfg = settings or get_settings()
    resolved_cache = cache or _get_forecast_cache(cfg)
    return ForecastService(
        analytics_repo=SqlAlchemyAnalyticsRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        budget_service=build_budget_service(session),
        snapshot_repo=SqlAlchemyForecastSnapshotRepository(session),
        cache=resolved_cache,
        refresher=_forecast_refresher(session, cfg, resolved_cache),
        model_version=forecast_model_version(),
        cache_ttl_seconds=cfg.forecast_cache_ttl_seconds,
    )


_MANIFEST_LOADERS: dict[str, ManifestModelLoader] = {}
_MODEL_STATUS: dict[str, LoadedModelStatus] = {}


def _manifest_loader(settings: Settings) -> ManifestModelLoader:
    loader = _MANIFEST_LOADERS.get(settings.ml_model_name)
    if loader is None:
        loader = ManifestModelLoader(model_name=settings.ml_model_name)
        _MANIFEST_LOADERS[settings.ml_model_name] = loader
    return loader


def _bundle_from_manifest(settings: Settings) -> LoadedCategorizerBundle | None:
    """The production-manifest model, re-checked on every call (a stat), or None without one."""
    if not settings.ml_model_manifest_path:
        return None
    loader = _manifest_loader(settings)
    bundle = loader.load(resolve_repo_path(settings.ml_model_manifest_path), repo_root())
    if bundle is not None and loader.status is not None:
        _MODEL_STATUS[settings.ml_model_name] = loader.status
    return bundle


def _record_status(settings: Settings, bundle: LoadedCategorizerBundle, source: str) -> None:
    _MODEL_STATUS[settings.ml_model_name] = LoadedModelStatus(
        source="rules_fallback" if bundle.is_fallback else source,
        model_name=bundle.model_name,
        model_version=bundle.model_version,
        loaded_at=datetime.now(UTC),
    )


def loaded_model_status(settings: Settings) -> LoadedModelStatus:
    """What this process serves (for /health and Model Health)."""
    _get_or_load_categorizer_bundle(settings)
    return _MODEL_STATUS[settings.ml_model_name]


def _get_or_load_categorizer_bundle(settings: Settings) -> LoadedCategorizerBundle:
    from_manifest = _bundle_from_manifest(settings)
    if from_manifest is not None:
        return from_manifest
    key = (settings.ml_model_name, settings.ml_model_artifact_path)
    cached = _BUNDLE_CACHE.get(key)
    if cached is not None:
        return cached
    bundle = load_categorizer_bundle(
        model_name=settings.ml_model_name,
        artifact_path=settings.ml_model_artifact_path,
    )
    _BUNDLE_CACHE[key] = bundle
    _record_status(settings, bundle, "default_path")
    return bundle


async def warmup_categorizer_from_registry(
    session: AsyncSession, settings: Settings
) -> LoadedCategorizerBundle:
    """The served categoriser: the production manifest when present (hash-verified, reloaded when
    it changes); otherwise the active ``model_versions`` row or the default artifact path."""
    from_manifest = _bundle_from_manifest(settings)
    if from_manifest is not None:
        return from_manifest
    ml_repo = SqlAlchemyMlRepository(session)
    active = await ml_repo.get_active_model_version(settings.ml_model_name)
    if active is not None and not (
        active.artifact_path and resolve_repo_path(active.artifact_path).is_file()
    ):
        active = None  # e.g. the local registry was deleted: serve the default artifact
    artifact_path = (
        str(active.artifact_path) if active is not None else settings.ml_model_artifact_path
    )
    model_version = active.version if active is not None else "v3.0"
    bundle = load_categorizer_bundle(
        model_name=settings.ml_model_name,
        artifact_path=artifact_path,
        model_version=model_version,
    )
    _BUNDLE_CACHE[(settings.ml_model_name, settings.ml_model_artifact_path)] = bundle
    _record_status(settings, bundle, "registry_table" if active is not None else "default_path")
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
        audit=build_audit_trail(session),
    )


def build_audit_trail(session: AsyncSession) -> AuditTrail:
    """Construct AuditTrail with SQLAlchemy repository."""
    return AuditTrail(audit_repo=SqlAlchemyAuditRepository(session))


def build_auth_service(session: AsyncSession, settings: Settings) -> AuthService:
    """Construct AuthService with SQLAlchemy repositories."""
    return AuthService(
        user_repo=SqlAlchemyUserRepository(session),
        refresh_token_repo=SqlAlchemyRefreshTokenRepository(session),
        settings=settings,
        audit=build_audit_trail(session),
    )


def build_database_backup(settings: Settings) -> DatabaseBackup:
    """pg_dump of the configured database into BACKUP_DIR."""
    return pg_dump_backup(settings.database_url, resolve_repo_path(settings.backup_dir))


def build_demo_service(session: AsyncSession, settings: Settings) -> DemoService:
    """Construct DemoService (seed and reset of the single demo account)."""
    return DemoService(
        settings=settings,
        user_repo=SqlAlchemyUserRepository(session),
        user_data_repo=SqlAlchemyUserDataRepository(session),
        category_repo=SqlAlchemyCategoryRepository(session),
        # One entry for the seed itself, not one for every wallet it creates.
        wallet_service=build_wallet_service(session, audited=False),
        budget_service=build_budget_command_service(session, settings),
        goal_service=build_goal_service(session),
        backup=build_database_backup(settings),
        audit=build_audit_trail(session),
    )


def build_wallet_service(session: AsyncSession, *, audited: bool = True) -> WalletService:
    """Construct WalletService with SQLAlchemy repositories."""
    return WalletService(
        wallet_repo=SqlAlchemyWalletRepository(session),
        transaction_repo=SqlAlchemyTransactionRepository(session),
        audit=build_audit_trail(session) if audited else None,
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


def _celery_training_dispatcher(settings: Settings) -> TrainingDispatcher:
    def _send(task: str, kwargs: dict[str, object]) -> str:
        from lumen_api.workers.celery_app import celery_app

        # retry=False covers publishing only; the result-backend retries are capped in
        # workers/celery_app.py. Measured with the broker down: 7-9 s (64-80 s before the cap).
        result = celery_app.send_task(
            task, kwargs=kwargs, queue=settings.training_queue, retry=False
        )
        return str(result.id)

    return _send


def _celery_task_status(task_id: str) -> TrainingTaskState:
    from celery.result import AsyncResult  # type: ignore[import-untyped]

    from lumen_api.workers.celery_app import celery_app

    res = AsyncResult(task_id, app=celery_app)
    state = str(res.state)
    if state == "SUCCESS":
        value = res.result
        return TrainingTaskState(
            task_id=task_id, state=state, result=value if isinstance(value, dict) else None
        )
    if state == "FAILURE":
        return TrainingTaskState(task_id=task_id, state=state, error=str(res.result))
    return TrainingTaskState(task_id=task_id, state=state)


def _anomaly_version() -> str:
    from ml.models.anomaly.interface import (  # type: ignore[import-not-found]
        load_anomaly_thresholds,
    )

    return f"frugal-union-{load_anomaly_thresholds().version}"


def _recurring_version() -> str:
    from ml.models.recurring.interface import (  # type: ignore[import-not-found]
        load_recurring_thresholds,
    )

    return f"regularity-{load_recurring_thresholds().version}"


def build_model_monitoring_service(
    session: AsyncSession, settings: Settings | None = None
) -> ModelMonitoringService:
    """Construct ModelMonitoringService over the trainer's exported files and this database."""
    cfg = settings or get_settings()
    manifest = cfg.ml_model_manifest_path
    return ModelMonitoringService(
        catalog=ModelCatalog(
            root=repo_root(),
            categorizer_manifest=resolve_repo_path(manifest) if manifest else None,
            history_path=resolve_repo_path(cfg.retrain_history_path),
            evaluations_dir=resolve_repo_path(cfg.ml_evaluations_dir),
        ),
        ml_repo=SqlAlchemyMlRepository(session),
        monitoring_repo=SqlAlchemyMonitoringRepository(session),
        model_status=lambda: loaded_model_status(cfg),
        served_versions={
            "forecaster": forecast_model_version,
            "anomaly": _anomaly_version,
            "recurring": _recurring_version,
        },
        registry_names={
            CATEGORIZER: cfg.ml_model_name,
            "forecaster": "spending_forecaster",
            "anomaly": "anomaly_detector",
            "recurring": "recurring_detector",
        },
        audit=build_audit_trail(session),
    )


def build_model_lifecycle_service(
    session: AsyncSession,
    settings: Settings | None = None,
    *,
    dispatcher: TrainingDispatcher | None = None,
    status_reader: TaskStatusReader | None = None,
) -> ModelLifecycleService:
    """Construct ModelLifecycleService (retrain requests go to the trainer's Celery queue)."""
    cfg = settings or get_settings()
    return ModelLifecycleService(
        settings=cfg,
        ml_repo=SqlAlchemyMlRepository(session),
        replay_repo=SqlAlchemyReplayRepository(session),
        dispatcher=dispatcher or _celery_training_dispatcher(cfg),
        status_reader=status_reader or _celery_task_status,
        model_status=lambda: loaded_model_status(cfg),
        history_path=resolve_repo_path(cfg.retrain_history_path),
        audit=build_audit_trail(session),
    )
