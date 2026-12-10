from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Lumen"
    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://lumen:lumen_dev_password@postgres:5432/lumen"
    redis_url: str = "redis://redis:6379/0"
    # Shared cache / rate-limit backend. "memory" (default) is hermetic and per-process;
    # deployments with separate api + worker processes (docker-compose) set CACHE_BACKEND=redis.
    cache_backend: Literal["memory", "redis"] = "memory"
    redis_connect_timeout_seconds: float = 0.25
    redis_socket_timeout_seconds: float = 0.5
    # After a Redis failure, use the in-memory fallback for this long before retrying Redis.
    redis_retry_after_seconds: float = 30.0

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: list[str] = ["http://localhost:5173"]

    # Auth & Security
    jwt_secret_key: str = "dev-insecure-secret-change-in-production-32bytes"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    refresh_cookie_name: str = "lumen_refresh_token"
    refresh_cookie_secure: bool = False
    auth_rate_limit_requests: int = 10
    auth_rate_limit_window_seconds: int = 60

    # Demo / Simulator
    demo_stream_enabled: bool = True

    # ML Categorizer & Celery
    ml_model_name: str = "transaction_categorizer"
    ml_model_artifact_path: str = "ml/artifacts/categorizer/model_a_v3.joblib"
    ml_thresholds_path: str = "ml/config/categorizer_thresholds.yaml"
    ml_mapping_path: str = "ml/config/mapping.yaml"
    ml_celery_enabled: bool = False
    celery_task_always_eager: bool = False
    #: Import processing: rows per model call / commit, and the worker lease length.
    import_chunk_size: int = 256
    import_lease_seconds: int = 60


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
