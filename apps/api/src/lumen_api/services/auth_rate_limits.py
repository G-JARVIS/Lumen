"""Which auth requests share a rate-limit bucket (ADR-0018).

Password guesses and session refreshes are limited separately: a browser that reloads a lot must
not use up the sign-in attempts, and a burst of bad sign-ins must not sign anyone out.
"""

import hashlib
from dataclasses import dataclass
from uuid import UUID

from lumen_api.core.config import Settings
from lumen_api.services.rate_limit import RateLimiter


def _username_key(email: str) -> str:
    """Hashed, so that addresses never appear in Redis keys."""
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class AuthRateLimits:
    limiter: RateLimiter
    settings: Settings

    async def _credentials(self, key: str) -> None:
        await self.limiter.check(
            key=f"auth:{key}",
            limit=self.settings.auth_rate_limit_requests,
            window_seconds=self.settings.auth_rate_limit_window_seconds,
        )

    async def _session(self, key: str) -> None:
        await self.limiter.check(
            key=f"auth:{key}",
            limit=self.settings.auth_refresh_rate_limit_requests,
            window_seconds=self.settings.auth_refresh_rate_limit_window_seconds,
        )

    async def login(self, *, client_ip: str, email: str) -> None:
        """One address trying many accounts, and many addresses trying one account."""
        await self._credentials(f"login:ip:{client_ip}")
        await self._credentials(f"login:user:{_username_key(email)}")

    async def register(self, *, client_ip: str, email: str) -> None:
        await self._credentials(f"register:ip:{client_ip}")
        await self._credentials(f"register:user:{_username_key(email)}")

    async def demo(self, *, client_ip: str) -> None:
        await self._credentials(f"demo:ip:{client_ip}")

    async def password_check(self, *, user_id: UUID) -> None:
        """Signed-in actions that ask for the password again (change password, delete account)."""
        await self._credentials(f"password:user:{user_id}")

    async def refresh(self, *, client_ip: str, session_id: UUID | None) -> None:
        """Per session; requests whose cookie matches no session are limited per address."""
        await self._session(
            f"refresh:session:{session_id}" if session_id else f"refresh:ip:{client_ip}"
        )

    async def logout(self, *, client_ip: str) -> None:
        await self._session(f"logout:ip:{client_ip}")
