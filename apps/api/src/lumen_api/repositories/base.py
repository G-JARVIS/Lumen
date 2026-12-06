from typing import Protocol
from uuid import UUID


class UserScopedRepository(Protocol):
    """Marker protocol reminding all repositories to scope queries by user_id."""

    def scope_user_id(self, user_id: UUID) -> UUID:
        """Return validated user scope identifier."""
        ...
