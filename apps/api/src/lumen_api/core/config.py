from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET_KEY = "dev-insecure-secret-change-in-production-32bytes"
#: Keys printed in this repository: long enough to look real, but known to anyone who reads it.
PUBLIC_JWT_SECRET_KEYS = frozenset(
    {DEV_JWT_SECRET_KEY, "change-me-in-production-use-a-long-random-secret"}  # .env.example
)
MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # An empty variable (e.g. REGISTRATION_ENABLED= in .env, or ${VAR:-} in compose) means
        # "use the default", not "parse the empty string".
        env_ignore_empty=True,
        # A validation error must never echo the settings: they include secrets.
        hide_input_in_errors=True,
    )

    app_name: str = "Lumen"
    #: Unset means production, the strict case. Only an explicit "development" or "test" relaxes
    #: the JWT key check below.
    app_env: str = "production"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://lumen:lumen_dev_password@postgres:5432/lumen"
    #: Whether `docker compose up` applies pending migrations or only reports them.
    auto_migrate: bool = True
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
    jwt_secret_key: SecretStr = SecretStr(DEV_JWT_SECRET_KEY)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    #: A rotated refresh token still works for this long, for a page that was reloaded before it
    #: received the new cookie. Later reuse revokes the whole session. 0 turns the grace off.
    refresh_reuse_grace_seconds: int = Field(default=10, ge=0, le=60)
    refresh_cookie_name: str = "lumen_refresh_token"
    refresh_cookie_secure: bool = False
    #: Attempts that could guess a password: login and register, per address and per username.
    auth_rate_limit_requests: int = Field(default=10, ge=1)
    auth_rate_limit_window_seconds: int = Field(default=60, ge=1)
    #: Session refreshes (one per page load), per session. Never shares a bucket with the above.
    auth_refresh_rate_limit_requests: int = Field(default=60, ge=1)
    auth_refresh_rate_limit_window_seconds: int = Field(default=60, ge=1)

    # Registration. None means "open everywhere except production"; set REGISTRATION_ENABLED to
    # force it either way.
    registration_enabled: bool | None = None

    # Single-tenant demo mode: one seeded demo account, entered through POST /auth/demo.
    # Credentials come from the environment (.env, never committed).
    demo_mode_enabled: bool = False
    demo_user_email: str | None = None
    demo_user_password: SecretStr | None = None
    demo_user_full_name: str = "Demo User"
    #: Shared secret for admin-only endpoints (X-Admin-Token). Unset: those endpoints are 404.
    admin_token: SecretStr | None = None
    #: pg_dump backups taken before a demo reset deletes anything (git-ignored).
    backup_dir: str = "backups"

    # Demo / Simulator
    demo_stream_enabled: bool = True
    # Held-out dataset replay (ml/data/replay.py). Empty path = the default pool location.
    replay_pool_path: str | None = None
    replay_max_rows_per_tick: int = Field(default=200, ge=1, le=5000)

    # ML Categorizer & Celery
    ml_model_name: str = "transaction_categorizer"
    ml_model_artifact_path: str = "ml/artifacts/categorizer/model_a_v3.joblib"
    # Production manifest exported by the trainer (ml/registry/lifecycle.py). When the file exists
    # it decides the served model (hash-verified); empty disables manifest loading.
    ml_model_manifest_path: str | None = "ml/artifacts/categorizer/production.manifest.json"
    # Single-tenant retrain rule (ADR-0014): corrections of one merchant to one label needed.
    retrain_min_corrections: int = Field(default=3, ge=1, le=1000)
    #: Distinct eligible merchants needed, else the retrain is rejected ("insufficient feedback").
    retrain_min_merchants: int = Field(default=5, ge=1, le=10_000)
    training_queue: str = "training"
    retrain_history_path: str = "ml/artifacts/categorizer/retrain_history.jsonl"
    #: Stored predictions and training reference per registered version (ADR-0019).
    ml_evaluations_dir: str = "ml/artifacts/categorizer/evaluations"
    #: How often the beat service recomputes drift for Model Health.
    model_monitor_interval_seconds: int = Field(default=900, ge=60, le=86_400)
    ml_thresholds_path: str = "ml/config/categorizer_thresholds.yaml"
    ml_mapping_path: str = "ml/config/mapping.yaml"
    ml_celery_enabled: bool = False
    celery_task_always_eager: bool = False
    #: Precomputed forecasts (ADR-0015). "auto": Celery task when ML_CELERY_ENABLED, else inline
    #: after writes (tests). Writes within one debounce window share one precompute run.
    forecast_refresh_mode: Literal["auto", "celery", "inline"] = "auto"
    forecast_refresh_debounce_seconds: float = Field(default=10.0, ge=0.0, le=3600.0)
    forecast_cache_ttl_seconds: int = Field(default=86400, ge=60)
    #: Import processing: rows per model call / commit, and the worker lease length.
    import_chunk_size: int = 256
    import_lease_seconds: int = 60

    @model_validator(mode="after")
    def _require_private_jwt_key(self) -> Self:
        """Refuse to start with a signing key that others could know or guess."""
        if self.app_env.strip().lower() in ("development", "test"):
            return self
        key = self.jwt_secret_key.get_secret_value().strip()
        if not key:
            problem = "is empty"
        elif key in PUBLIC_JWT_SECRET_KEYS:
            # An empty environment variable ends up here too: it counts as unset.
            problem = "is unset or still the public default"
        elif len(key) < MIN_JWT_SECRET_LENGTH:
            problem = f"is shorter than {MIN_JWT_SECRET_LENGTH} characters"
        else:
            return self
        raise ValueError(
            f"JWT_SECRET_KEY {problem}. Refusing to start: anyone could forge sign-ins. "
            'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))". '
            "Only APP_ENV=development or APP_ENV=test may run without a private key."
        )

    @property
    def registration_open(self) -> bool:
        """Whether POST /auth/register accepts new accounts."""
        if self.registration_enabled is not None:
            return self.registration_enabled
        return self.app_env.strip().lower() != "production"

    @property
    def demo_email_normalized(self) -> str | None:
        """The configured demo user's email, lower-cased, or None when unset."""
        if not self.demo_user_email:
            return None
        return self.demo_user_email.strip().lower()


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
