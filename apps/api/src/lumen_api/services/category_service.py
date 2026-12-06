from uuid import UUID

from lumen_api.domain.entities import Category
from lumen_api.domain.errors import NotFoundError, ValidationError
from lumen_api.domain.repositories import CategoryRepository


class CategoryService:
    """Application service for system and user-defined categories."""

    def __init__(self, *, category_repo: CategoryRepository) -> None:
        self._categories = category_repo

    async def list_categories(self, *, user_id: UUID) -> list[Category]:
        return await self._categories.list_for_user(user_id)

    async def create_category(
        self,
        *,
        user_id: UUID,
        name: str,
        parent_id: UUID | None = None,
        icon: str | None = None,
        colour: str | None = None,
    ) -> Category:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValidationError(
                code="CATEGORY_INVALID_NAME",
                message="Category name cannot be empty.",
            )
        if parent_id is not None:
            parent = await self._categories.get_accessible(user_id, parent_id)
            if parent is None:
                raise NotFoundError(
                    code="CATEGORY_NOT_FOUND",
                    message="Parent category not found.",
                )
        return await self._categories.create_for_user(
            user_id=user_id,
            name=cleaned_name,
            parent_id=parent_id,
            icon=icon,
            colour=colour,
        )
