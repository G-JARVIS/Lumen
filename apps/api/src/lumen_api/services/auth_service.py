from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from lumen_api.core.config import Settings
from lumen_api.domain.entities import User
from lumen_api.domain.errors import AuthenticationError, ConflictError
from lumen_api.domain.repositories import RefreshTokenRepository, UserRepository
from lumen_api.services.security import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


@dataclass(slots=True)
class AuthResult:
    user: User
    access_token: str
    expires_in: int
    refresh_token: str


class AuthService:
    """Application service handling registration, login, token rotation, and logout."""

    def __init__(
        self,
        *,
        user_repo: UserRepository,
        refresh_token_repo: RefreshTokenRepository,
        settings: Settings,
    ) -> None:
        self._users = user_repo
        self._refresh_tokens = refresh_token_repo
        self._settings = settings

    async def register(
        self,
        *,
        email: str,
        password: str,
        full_name: str | None,
    ) -> AuthResult:
        normalized_email = email.strip().lower()
        existing = await self._users.get_by_email(normalized_email)
        if existing is not None:
            raise ConflictError(
                code="AUTH_EMAIL_EXISTS",
                message="An account with this email already exists.",
            )

        user = await self._users.create(
            email=normalized_email,
            password_hash=hash_password(password),
            full_name=full_name.strip() if full_name else None,
        )
        return await self._issue_tokens(user=user, family_id=uuid4())

    async def login(self, *, email: str, password: str) -> AuthResult:
        normalized_email = email.strip().lower()
        user = await self._users.get_by_email(normalized_email)
        if user is None or not verify_password(user.password_hash, password):
            raise AuthenticationError(
                code="AUTH_INVALID_CREDENTIALS",
                message="Invalid email or password.",
            )
        if not user.is_active:
            raise AuthenticationError(
                code="AUTH_INACTIVE_USER",
                message="User account is inactive.",
            )
        return await self._issue_tokens(user=user, family_id=uuid4())

    async def refresh(self, *, raw_refresh_token: str | None) -> AuthResult:
        if not raw_refresh_token:
            raise AuthenticationError(
                code="AUTH_REFRESH_MISSING",
                message="Refresh token cookie is missing.",
            )

        token_hash = hash_refresh_token(raw_refresh_token)
        stored = await self._refresh_tokens.get_by_token_hash(token_hash)
        if stored is None:
            raise AuthenticationError(
                code="AUTH_REFRESH_INVALID",
                message="Invalid refresh token.",
            )

        now = datetime.now(UTC)
        if stored.revoked_at is not None:
            # Reuse detected: revoke the entire token family to protect the user.
            await self._refresh_tokens.revoke_family(stored.family_id, revoked_at=now)
            raise AuthenticationError(
                code="AUTH_REFRESH_REUSED",
                message="Refresh token has already been used or revoked.",
            )

        if _ensure_utc(stored.expires_at) <= now:
            await self._refresh_tokens.revoke(stored.id, revoked_at=now)
            raise AuthenticationError(
                code="AUTH_REFRESH_EXPIRED",
                message="Refresh token has expired.",
            )

        user = await self._users.get_by_id(stored.user_id)
        if user is None or not user.is_active:
            await self._refresh_tokens.revoke(stored.id, revoked_at=now)
            raise AuthenticationError(
                code="AUTH_INACTIVE_USER",
                message="User account is inactive or not found.",
            )

        raw_new, hash_new = generate_refresh_token()
        expires_at = now + timedelta(days=self._settings.refresh_token_expire_days)
        new_token = await self._refresh_tokens.create(
            user_id=user.id,
            token_hash=hash_new,
            family_id=stored.family_id,
            expires_at=expires_at,
        )
        await self._refresh_tokens.revoke(
            stored.id,
            revoked_at=now,
            replaced_by_id=new_token.id,
        )

        access_token, expires_in = create_access_token(user_id=user.id, settings=self._settings)
        return AuthResult(
            user=user,
            access_token=access_token,
            expires_in=expires_in,
            refresh_token=raw_new,
        )

    async def logout(self, *, raw_refresh_token: str | None) -> None:
        if not raw_refresh_token:
            return
        token_hash = hash_refresh_token(raw_refresh_token)
        stored = await self._refresh_tokens.get_by_token_hash(token_hash)
        if stored is not None and stored.revoked_at is None:
            await self._refresh_tokens.revoke(
                stored.id,
                revoked_at=datetime.now(UTC),
            )

    async def get_current_user(self, *, access_token: str) -> User:
        user_id = decode_access_token(token=access_token, settings=self._settings)
        user = await self._users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError(
                code="AUTH_USER_NOT_FOUND",
                message="User account not found or inactive.",
            )
        return user

    async def _issue_tokens(self, *, user: User, family_id: UUID) -> AuthResult:
        now = datetime.now(UTC)
        raw_refresh, hash_refresh = generate_refresh_token()
        expires_at = now + timedelta(days=self._settings.refresh_token_expire_days)
        await self._refresh_tokens.create(
            user_id=user.id,
            token_hash=hash_refresh,
            family_id=family_id,
            expires_at=expires_at,
        )
        access_token, expires_in = create_access_token(user_id=user.id, settings=self._settings)
        return AuthResult(
            user=user,
            access_token=access_token,
            expires_in=expires_in,
            refresh_token=raw_refresh,
        )
