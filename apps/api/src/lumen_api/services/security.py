import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from lumen_api.core.config import Settings
from lumen_api.domain.errors import AuthenticationError

_PASSWORD_HASHER = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against an Argon2 hash."""
    try:
        return _PASSWORD_HASHER.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def create_access_token(*, user_id: UUID, settings: Settings) -> tuple[str, int]:
    """Create a short-lived signed JWT access token and return (token, expires_in_seconds)."""
    expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    token = jwt.encode(
        payload, settings.jwt_secret_key.get_secret_value(), algorithm=settings.jwt_algorithm
    )
    return token, int(expires_delta.total_seconds())


def decode_access_token(*, token: str, settings: Settings) -> UUID:
    """Validate and decode a JWT access token into the subject user_id."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError(
            code="AUTH_TOKEN_EXPIRED",
            message="Access token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError(
            code="AUTH_INVALID_TOKEN",
            message="Invalid access token.",
        ) from exc

    if payload.get("type") != "access" or not isinstance(payload.get("sub"), str):
        raise AuthenticationError(
            code="AUTH_INVALID_TOKEN",
            message="Invalid access token.",
        )

    try:
        return UUID(payload["sub"])
    except ValueError as exc:
        raise AuthenticationError(
            code="AUTH_INVALID_TOKEN",
            message="Invalid access token.",
        ) from exc


def generate_refresh_token() -> tuple[str, str]:
    """Generate a cryptographically random refresh token and its SHA-256 hex digest."""
    raw_token = secrets.token_urlsafe(48)
    return raw_token, hash_refresh_token(raw_token)


def hash_refresh_token(raw_token: str) -> str:
    """Hash a raw refresh token using SHA-256 for database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
