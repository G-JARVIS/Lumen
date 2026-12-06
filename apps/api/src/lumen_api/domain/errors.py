from typing import Any


class DomainError(Exception):
    """Base error for domain and application rule violations."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class ConflictError(DomainError):
    """Raised when a resource conflicts with existing state."""

    def __init__(
        self,
        *,
        code: str = "CONFLICT",
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=409, details=details)


class AuthenticationError(DomainError):
    """Raised when authentication fails."""

    def __init__(
        self,
        *,
        code: str = "AUTH_UNAUTHORIZED",
        message: str = "Authentication required.",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=401, details=details)


class AuthorizationError(DomainError):
    """Raised when a user lacks permission to access a resource."""

    def __init__(
        self,
        *,
        code: str = "FORBIDDEN",
        message: str = "You do not have permission to access this resource.",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=403, details=details)


class NotFoundError(DomainError):
    """Raised when a requested resource does not exist in user scope."""

    def __init__(
        self,
        *,
        code: str = "NOT_FOUND",
        message: str = "Resource not found.",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=404, details=details)


class ValidationError(DomainError):
    """Raised when business validation fails."""

    def __init__(
        self,
        *,
        code: str = "VALIDATION_ERROR",
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class RateLimitError(DomainError):
    """Raised when rate limit is exceeded."""

    def __init__(
        self,
        *,
        code: str = "RATE_LIMIT_EXCEEDED",
        message: str = "Too many requests. Please try again later.",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=429, details=details)
