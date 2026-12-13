import hmac
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from lumen_api.core.config import Settings, get_settings
from lumen_api.core.database import get_db_session
from lumen_api.domain.entities import User
from lumen_api.domain.errors import AuthenticationError, AuthorizationError, NotFoundError
from lumen_api.domain.model_monitoring import MonitoringScope
from lumen_api.services.analytics_service import AnalyticsService
from lumen_api.services.audit_service import AuditTrail
from lumen_api.services.auth_rate_limits import AuthRateLimits
from lumen_api.services.auth_service import AuthService
from lumen_api.services.budget_service import BudgetService
from lumen_api.services.category_service import CategoryService
from lumen_api.services.demo_service import DemoService
from lumen_api.services.factories import (
    build_analytics_service,
    build_audit_trail,
    build_auth_service,
    build_budget_command_service,
    build_category_service,
    build_demo_service,
    build_forecast_service,
    build_goal_service,
    build_ingestion_service,
    build_insight_service,
    build_ml_service,
    build_model_lifecycle_service,
    build_model_monitoring_service,
    build_notification_service,
    build_replay_service,
    build_transaction_service,
    build_wallet_service,
)
from lumen_api.services.forecast_service import ForecastService
from lumen_api.services.goal_service import GoalService
from lumen_api.services.ingestion_service import (
    IngestionService,
    InMemoryCsvUploadStore,
)
from lumen_api.services.insight_service import InsightService
from lumen_api.services.ml_service import MlService
from lumen_api.services.model_lifecycle_service import ModelLifecycleService
from lumen_api.services.model_monitoring_service import ModelMonitoringService
from lumen_api.services.notification_service import NotificationService
from lumen_api.services.rate_limit import (
    InMemoryRateLimiter,
    RateLimiter,
    RedisWithFallbackRateLimiter,
)
from lumen_api.services.replay_service import ReplayService
from lumen_api.services.transaction_service import TransactionService
from lumen_api.services.wallet_service import WalletService

_bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache
def _cached_rate_limiter(
    backend: str, redis_url: str, connect_timeout: float, socket_timeout: float, retry_after: float
) -> RateLimiter:
    if backend != "redis":
        return InMemoryRateLimiter()
    return RedisWithFallbackRateLimiter(
        redis_url,
        connect_timeout_seconds=connect_timeout,
        socket_timeout_seconds=socket_timeout,
        retry_after_seconds=retry_after,
    )


def get_rate_limiter(
    settings: Annotated[Settings, Depends(get_settings)],
) -> RateLimiter:
    return _cached_rate_limiter(
        settings.cache_backend,
        settings.redis_url,
        settings.redis_connect_timeout_seconds,
        settings.redis_socket_timeout_seconds,
        settings.redis_retry_after_seconds,
    )


def get_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def get_auth_rate_limits(
    settings: Annotated[Settings, Depends(get_settings)],
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> AuthRateLimits:
    return AuthRateLimits(limiter=limiter, settings=settings)


def get_auth_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthService:
    return build_auth_service(session, settings)


def get_audit_trail(
    session: Annotated[Any, Depends(get_db_session)],
) -> AuditTrail:
    return build_audit_trail(session)


def get_wallet_service(
    session: Annotated[Any, Depends(get_db_session)],
) -> WalletService:
    return build_wallet_service(session)


def get_category_service(
    session: Annotated[Any, Depends(get_db_session)],
) -> CategoryService:
    return build_category_service(session)


def get_transaction_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TransactionService:
    return build_transaction_service(session, settings)


def get_budget_service(
    session: Annotated[Any, Depends(get_db_session)],
) -> BudgetService:
    return build_budget_command_service(session)


def get_goal_service(
    session: Annotated[Any, Depends(get_db_session)],
) -> GoalService:
    return build_goal_service(session)


def get_analytics_service(
    session: Annotated[Any, Depends(get_db_session)],
) -> AnalyticsService:
    return build_analytics_service(session)


def get_notification_service(
    session: Annotated[Any, Depends(get_db_session)],
) -> NotificationService:
    return build_notification_service(session)


def get_ingestion_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> IngestionService:
    return build_ingestion_service(session, settings)


def get_ml_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MlService:
    return build_ml_service(session, settings)


def get_forecast_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ForecastService:
    return build_forecast_service(session, settings)


def get_insight_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> InsightService:
    return build_insight_service(session, settings)


@lru_cache
def get_csv_upload_store() -> InMemoryCsvUploadStore:
    return InMemoryCsvUploadStore()


def get_demo_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DemoService:
    return build_demo_service(session, settings)


def get_model_lifecycle_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ModelLifecycleService:
    return build_model_lifecycle_service(session, settings)


def get_model_monitoring_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ModelMonitoringService:
    return build_model_monitoring_service(session, settings)


def get_replay_service(
    session: Annotated[Any, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReplayService:
    return build_replay_service(session, settings)


async def require_admin(
    settings: Annotated[Settings, Depends(get_settings)],
    x_admin_token: Annotated[str | None, Header()] = None,
) -> None:
    """Admin-only endpoints: a shared secret from the environment, compared in constant time.

    With no ADMIN_TOKEN configured the endpoints do not exist (404), so a deployment that never
    sets one exposes nothing.
    """
    if settings.admin_token is None or not settings.admin_token.get_secret_value():
        raise NotFoundError(code="NOT_FOUND", message="Not found.")
    expected = settings.admin_token.get_secret_value().encode()
    if x_admin_token is None or not hmac.compare_digest(x_admin_token.encode(), expected):
        raise AuthorizationError(code="ADMIN_TOKEN_INVALID", message="Admin token required.")


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError(
            code="AUTH_MISSING_TOKEN",
            message="Bearer access token is required.",
        )
    return await auth_service.get_current_user(access_token=credentials.credentials)


async def get_monitoring_scope(
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    x_admin_token: Annotated[str | None, Header()] = None,
) -> MonitoringScope:
    """Who may read Model Health, and whose rows they see: an operator with the admin token sees
    all accounts together, the demo account sees its own, and nobody else sees anything."""
    if x_admin_token is not None:
        await require_admin(settings, x_admin_token)
        return MonitoringScope()
    user = await get_current_user(credentials, auth_service)
    if not user.is_demo:
        raise AuthorizationError(
            code="MODEL_HEALTH_DEMO_ONLY",
            message="Model Health is open to the demo account and to operators only.",
        )
    return MonitoringScope(user_id=user.id)
