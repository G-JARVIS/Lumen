from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from lumen_api.core.config import Settings
from lumen_api.domain.audit import AuditAction, AuditActor
from lumen_api.domain.entities import RefreshToken, User
from lumen_api.domain.errors import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
)
from lumen_api.domain.repositories import RefreshTokenRepository, UserRepository
from lumen_api.services.audit_service import AuditTrail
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
        audit: AuditTrail | None = None,
    ) -> None:
        self._audit = audit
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
        if not self._settings.registration_open:
            raise AuthorizationError(
                code="AUTH_REGISTRATION_CLOSED",
                message=(
                    "Registration is closed on this deployment. "
                    "It runs a single demo account: use 'Enter demo' on the sign-in page."
                ),
            )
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
            await self._login_failed(user, "wrong password" if user else "unknown account")
            raise AuthenticationError(
                code="AUTH_INVALID_CREDENTIALS",
                message="Invalid email or password.",
            )
        if not user.is_active:
            await self._login_failed(user, "inactive account")
            raise AuthenticationError(
                code="AUTH_INACTIVE_USER",
                message="User account is inactive.",
            )
        return await self._issue_tokens(user=user, family_id=uuid4())

    async def _login_failed(self, user: User | None, reason: str) -> None:
        """Audited without the typed email: people type passwords into that field."""
        if self._audit is not None:
            await self._audit.record(
                AuditAction.LOGIN_FAILED,
                actor=AuditActor.ANONYMOUS,
                target_type="account",
                target_id=user.id if user is not None else None,
                user_id=user.id if user is not None else None,
                metadata={"reason": reason},
            )

    async def login_demo(self) -> AuthResult:
        """Sign in as the configured demo user; the client never sees its password."""
        demo_email = self._settings.demo_email_normalized
        if not self._settings.demo_mode_enabled or demo_email is None:
            raise NotFoundError(code="DEMO_DISABLED", message="Demo mode is not enabled.")
        user = await self._users.get_by_email(demo_email)
        if user is not None and not user.is_demo:
            # Password-less sign-in must never open an ordinary account that has this address.
            raise NotFoundError(
                code="DEMO_ACCOUNT_NOT_FLAGGED",
                message=(
                    "The configured demo account is not flagged as a demo account "
                    "(run the mark-demo command if it really is one)."
                ),
            )
        if user is None or not user.is_active:
            raise NotFoundError(
                code="DEMO_NOT_SEEDED",
                message="The demo account has not been created yet (run the seed-demo command).",
            )
        return await self._issue_tokens(user=user, family_id=uuid4())

    def _forbid_demo(self, user: User, *, action: str) -> None:
        if user.is_demo:
            raise AuthorizationError(
                code="DEMO_ACCOUNT_LOCKED",
                message=f"The shared demo account cannot {action}.",
            )

    async def change_password(
        self, *, user: User, current_password: str, new_password: str
    ) -> None:
        self._forbid_demo(user, action="change its password")
        if not verify_password(user.password_hash, current_password):
            raise AuthenticationError(
                code="AUTH_INVALID_CREDENTIALS",
                message="Current password is incorrect.",
            )
        await self._users.update_password_hash(user.id, hash_password(new_password))
        # Every other session must sign in again with the new password.
        await self._refresh_tokens.revoke_all_for_user(user.id, revoked_at=datetime.now(UTC))

    async def delete_account(self, *, user: User, password: str) -> None:
        self._forbid_demo(user, action="be deleted")
        if not verify_password(user.password_hash, password):
            raise AuthenticationError(
                code="AUTH_INVALID_CREDENTIALS",
                message="Password is incorrect.",
            )
        await self._users.delete(user.id)

    async def find_session_id(self, *, raw_refresh_token: str) -> UUID | None:
        """The sign-in this refresh token belongs to; it stays the same when the token rotates."""
        stored = await self._refresh_tokens.get_by_token_hash(hash_refresh_token(raw_refresh_token))
        return stored.family_id if stored is not None else None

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
        in_grace = await self._in_reuse_grace(stored, now=now)
        if stored.revoked_at is not None and not in_grace:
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
        if not in_grace:  # already revoked otherwise; revoking again would extend the grace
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

    async def _in_reuse_grace(self, stored: RefreshToken, *, now: datetime) -> bool:
        """Whether a spent token may be used again: rotated moments ago, in a live session.

        A reload can cut off the response that carried the new cookie, so the browser honestly
        sends the old one again. Tokens ended by logout, password change or reuse have no
        replacement or no live session, and never qualify.
        """
        if stored.revoked_at is None or stored.replaced_by_id is None:
            return False
        grace = timedelta(seconds=self._settings.refresh_reuse_grace_seconds)
        if now - _ensure_utc(stored.revoked_at) >= grace:
            return False
        return await self._refresh_tokens.has_live_token(stored.family_id, now=now)

    async def logout(self, *, raw_refresh_token: str | None) -> None:
        if not raw_refresh_token:
            return
        token_hash = hash_refresh_token(raw_refresh_token)
        stored = await self._refresh_tokens.get_by_token_hash(token_hash)
        if stored is not None:
            # The whole session: a refresh repeated within the grace period leaves more than one
            # live token behind.
            await self._refresh_tokens.revoke_family(stored.family_id, revoked_at=datetime.now(UTC))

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
