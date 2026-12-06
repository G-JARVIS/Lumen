from typing import Annotated

from fastapi import APIRouter, Depends, status

from lumen_api.api.deps import get_category_service, get_current_user
from lumen_api.api.schemas import (
    CategoryCreateRequest,
    CategoryResponse,
    ErrorResponse,
)
from lumen_api.domain.entities import User
from lumen_api.services.category_service import CategoryService

router = APIRouter(prefix="/api/v1/categories", tags=["categories"])


@router.get(
    "",
    response_model=list[CategoryResponse],
    summary="List system and user-defined categories",
    responses={401: {"model": ErrorResponse}},
)
async def list_categories(
    current_user: Annotated[User, Depends(get_current_user)],
    category_service: Annotated[CategoryService, Depends(get_category_service)],
) -> list[CategoryResponse]:
    categories = await category_service.list_categories(user_id=current_user.id)
    return [CategoryResponse.model_validate(c) for c in categories]


@router.post(
    "",
    response_model=CategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a custom user category",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def create_category(
    payload: CategoryCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    category_service: Annotated[CategoryService, Depends(get_category_service)],
) -> CategoryResponse:
    category = await category_service.create_category(
        user_id=current_user.id,
        name=payload.name,
        parent_id=payload.parent_id,
        icon=payload.icon,
        colour=payload.colour,
    )
    return CategoryResponse.model_validate(category)
