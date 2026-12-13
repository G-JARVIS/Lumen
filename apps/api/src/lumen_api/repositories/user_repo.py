from datetime import datetime
from uuid import UUID

from sqlalchemy import Table, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.core.database import Base
from lumen_api.domain.entities import RefreshToken, User
from lumen_api.domain.errors import ConflictError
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
        is_demo=model.is_demo,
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
        is_demo: bool = False,
    ) -> User:
        model = UserModel(
            email=email,
            password_hash=password_hash,
            full_name=full_name,
            is_demo=is_demo,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_user(model)

    async def update_password_hash(self, user_id: UUID, password_hash: str) -> None:
        stmt = update(UserModel).where(UserModel.id == user_id).values(password_hash=password_hash)
        await self._session.execute(stmt)
        await self._session.commit()

    async def mark_demo(self, user_id: UUID) -> None:
        await self._session.execute(
            update(UserModel).where(UserModel.id == user_id).values(is_demo=True)
        )
        await self._session.commit()

    async def delete(self, user_id: UUID) -> None:
        """Delete the user row; every user-owned table cascades on users.id."""
        await self._session.execute(delete(UserModel).where(UserModel.id == user_id))
        await self._session.commit()


#: Tables that the purge keeps: the account itself, its sessions, and the audit trail.
_PURGE_EXCLUDED_TABLES = frozenset({"users", "refresh_tokens", "audit_log"})


class SqlAlchemyUserDataRepository:
    """Counts and deletes every row a demo user owns while keeping the account."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _owned_tables() -> list[Table]:
        """Children before parents, so the purge never relies on database-level cascades."""
        return [
            table
            for table in reversed(Base.metadata.sorted_tables)
            if table.name not in _PURGE_EXCLUDED_TABLES and "user_id" in table.c
        ]

    async def count_user_data(self, user_id: UUID) -> dict[str, int]:
        counts: dict[str, int] = {}
        for table in self._owned_tables():
            stmt = select(func.count()).select_from(table).where(table.c.user_id == user_id)
            count = int((await self._session.execute(stmt)).scalar_one())
            if count:
                counts[table.name] = count
        return counts

    async def purge_demo_data(self, user_id: UUID) -> dict[str, int]:
        # The service checks the flag too; this check shares the transaction with the deletes, and
        # the row lock stops the flag from changing in between.
        flagged = (
            await self._session.execute(
                select(UserModel.is_demo).where(UserModel.id == user_id).with_for_update()
            )
        ).scalar_one_or_none()
        if flagged is not True:
            await self._session.rollback()
            raise ConflictError(
                code="DEMO_ACCOUNT_NOT_FLAGGED",
                message="Refusing to delete data: this account is not flagged is_demo.",
            )
        deleted: dict[str, int] = {}
        for table in self._owned_tables():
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

    async def has_live_token(self, family_id: UUID, *, now: datetime) -> bool:
        stmt = (
            select(RefreshTokenModel.id)
            .where(
                RefreshTokenModel.family_id == family_id,
                RefreshTokenModel.revoked_at.is_(None),
                RefreshTokenModel.expires_at > now,
            )
            .limit(1)
        )
        return (await self._session.execute(stmt)).first() is not None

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
