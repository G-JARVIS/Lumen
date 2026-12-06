from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumen_api.domain.entities import Category
from lumen_api.repositories.models import CategoryModel


def _to_category(model: CategoryModel) -> Category:
    return Category(
        id=model.id,
        user_id=model.user_id,
        parent_id=model.parent_id,
        name=model.name,
        is_system=model.is_system,
        icon=model.icon,
        colour=model.colour,
        created_at=model.created_at,
    )


class SqlAlchemyCategoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_user(self, user_id: UUID) -> list[Category]:
        stmt = (
            select(CategoryModel)
            .where(or_(CategoryModel.is_system.is_(True), CategoryModel.user_id == user_id))
            .order_by(CategoryModel.is_system.desc(), CategoryModel.name.asc())
        )
        result = await self._session.execute(stmt)
        return [_to_category(row) for row in result.scalars().all()]

    async def get_accessible(self, user_id: UUID, category_id: UUID) -> Category | None:
        stmt = select(CategoryModel).where(
            CategoryModel.id == category_id,
            or_(CategoryModel.is_system.is_(True), CategoryModel.user_id == user_id),
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_category(model) if model is not None else None

    async def create_for_user(
        self,
        *,
        user_id: UUID,
        name: str,
        parent_id: UUID | None = None,
        icon: str | None = None,
        colour: str | None = None,
    ) -> Category:
        model = CategoryModel(
            user_id=user_id,
            parent_id=parent_id,
            name=name,
            is_system=False,
            icon=icon,
            colour=colour,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return _to_category(model)
