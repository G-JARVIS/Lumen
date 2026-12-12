from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.core.database import Base
from lumen_api.domain.entities import RefreshToken, User
from lumen_api.repositories.models import RefreshTokenModel, UserModel


def _to_user(model: UserModel) -> User:
    return User(
        id=model.id,
        email=model.email,
        password_hash=model.password_hash,
        full_name=model.full_name,
        is_active=model.is_active,
        created_at=model.created_at,
        updated_at=model.updated_at,
        timezone=model.timezone,
    )


def _to_refresh_token(model: RefreshTokenModel) -> RefreshToken:
    return RefreshToken(
        id=model.id,
        user_id=model.user_id,
        token_hash=model.token_hash,
        family_id=model.family_id,
        expires_at=model.expires_at,
        revoked_at=model.revoked_at,
        replaced_by_id=model.replaced_by_id,
        created_at=model.created_at,
    )


class SqlAlchemyUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: UUID) -> User | None:
        stmt = select(UserModel).where(UserModel.id == user_id)
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_user(model) if model is not None else None

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(UserModel).where(UserModel.email == email)
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_user(model) if model is not None else None

    async def create(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str | None,
    ) -> User:
        model = UserModel(
            email=email,
            password_hash=password_hash,
            full_name=full_name,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_user(model)

    async def update_password_hash(self, user_id: UUID, password_hash: str) -> None:
        stmt = update(UserModel).where(UserModel.id == user_id).values(password_hash=password_hash)
        await self._session.execute(stmt)
        await self._session.commit()

    async def delete(self, user_id: UUID) -> None:
        """Delete the user row; every user-owned table cascades on users.id."""
        await self._session.execute(delete(UserModel).where(UserModel.id == user_id))
        await self._session.commit()


#: Tables that the purge keeps: the account itself, its sessions, and the audit trail.
_PURGE_EXCLUDED_TABLES = frozenset({"users", "refresh_tokens", "audit_log"})


class SqlAlchemyUserDataRepository:
    """Deletes every row a user owns while keeping the account (used by the demo reset)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def purge_user_data(self, user_id: UUID) -> dict[str, int]:
        deleted: dict[str, int] = {}
        # Children before parents, so the purge never relies on database-level cascades.
        for table in reversed(Base.metadata.sorted_tables):
            if table.name in _PURGE_EXCLUDED_TABLES or "user_id" not in table.c:
                continue
            result = await self._session.execute(delete(table).where(table.c.user_id == user_id))
            count = int(getattr(result, "rowcount", 0) or 0)
            if count:
                deleted[table.name] = count
        await self._session.commit()
        return deleted


class SqlAlchemyRefreshTokenRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        user_id: UUID,
        token_hash: str,
        family_id: UUID,
        expires_at: datetime,
    ) -> RefreshToken:
        model = RefreshTokenModel(
            user_id=user_id,
            token_hash=token_hash,
            family_id=family_id,
            expires_at=expires_at,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_refresh_token(model)

    async def get_by_token_hash(self, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshTokenModel).where(RefreshTokenModel.token_hash == token_hash)
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_refresh_token(model) if model is not None else None

    async def revoke(
        self,
        token_id: UUID,
        *,
        revoked_at: datetime,
        replaced_by_id: UUID | None = None,
    ) -> None:
        stmt = (
            update(RefreshTokenModel)
            .where(RefreshTokenModel.id == token_id)
            .values(revoked_at=revoked_at, replaced_by_id=replaced_by_id)
        )
        await self._session.execute(stmt)
        await self._session.commit()

    async def revoke_all_for_user(self, user_id: UUID, *, revoked_at: datetime) -> None:
        stmt = (
            update(RefreshTokenModel)
            .where(
                RefreshTokenModel.user_id == user_id,
                RefreshTokenModel.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
        )
        await self._session.execute(stmt)
        await self._session.commit()

    async def revoke_family(self, family_id: UUID, *, revoked_at: datetime) -> None:
        stmt = (
            update(RefreshTokenModel)
            .where(
                RefreshTokenModel.family_id == family_id,
                RefreshTokenModel.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
        )
        await self._session.execute(stmt)
        await self._session.commit()
