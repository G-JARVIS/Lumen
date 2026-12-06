from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from lumen_api.api.deps import get_current_user, get_transaction_service
from lumen_api.api.schemas import (
    ErrorResponse,
    TransactionCreateRequest,
    TransactionPageResponse,
    TransactionResponse,
    TransactionUpdateRequest,
)
from lumen_api.domain.entities import (
    TransactionFilter,
    TransactionSplitInput,
    TransactionType,
    User,
)
from lumen_api.services.transaction_service import TransactionService

router = APIRouter(prefix="/api/v1/transactions", tags=["transactions"])


@router.get(
    "",
    response_model=TransactionPageResponse,
    summary="List transactions with filters and cursor pagination",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def list_transactions(
    current_user: Annotated[User, Depends(get_current_user)],
    transaction_service: Annotated[TransactionService, Depends(get_transaction_service)],
    start_date: Annotated[datetime | None, Query()] = None,
    end_date: Annotated[datetime | None, Query()] = None,
    wallet_id: Annotated[UUID | None, Query()] = None,
    category_id: Annotated[UUID | None, Query()] = None,
    type: Annotated[TransactionType | None, Query()] = None,
    min_amount_minor: Annotated[int | None, Query(ge=0)] = None,
    max_amount_minor: Annotated[int | None, Query(ge=0)] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    tag: Annotated[str | None, Query(max_length=64)] = None,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TransactionPageResponse:
    filters = TransactionFilter(
        start_date=start_date,
        end_date=end_date,
        wallet_id=wallet_id,
        category_id=category_id,
        type=type,
        min_amount_minor=min_amount_minor,
        max_amount_minor=max_amount_minor,
        search=search,
        tag=tag,
    )
    page = await transaction_service.list_transactions(
        user_id=current_user.id,
        filters=filters,
        cursor=cursor,
        limit=limit,
    )
    return TransactionPageResponse.model_validate(page)


@router.post(
    "",
    response_model=TransactionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a transaction with optional tags and splits",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def create_transaction(
    payload: TransactionCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    transaction_service: Annotated[TransactionService, Depends(get_transaction_service)],
) -> TransactionResponse:
    splits = [
        TransactionSplitInput(
            category_id=s.category_id,
            amount_minor=s.amount_minor,
            note=s.note,
        )
        for s in payload.splits
    ]
    txn = await transaction_service.create_transaction(
        user_id=current_user.id,
        wallet_id=payload.wallet_id,
        amount_minor=payload.amount_minor,
        txn_type=payload.type,
        category_id=payload.category_id,
        merchant_raw=payload.merchant_raw,
        description=payload.description,
        occurred_at=payload.occurred_at,
        source=payload.source,
        tags=payload.tags,
        splits=splits,
    )
    return TransactionResponse.model_validate(txn)


@router.get(
    "/{transaction_id}",
    response_model=TransactionResponse,
    summary="Get a transaction by ID",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def get_transaction(
    transaction_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    transaction_service: Annotated[TransactionService, Depends(get_transaction_service)],
) -> TransactionResponse:
    txn = await transaction_service.get_transaction(
        user_id=current_user.id, transaction_id=transaction_id
    )
    return TransactionResponse.model_validate(txn)


@router.patch(
    "/{transaction_id}",
    response_model=TransactionResponse,
    summary="Update a transaction",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def update_transaction(
    transaction_id: UUID,
    payload: TransactionUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    transaction_service: Annotated[TransactionService, Depends(get_transaction_service)],
) -> TransactionResponse:
    splits = (
        [
            TransactionSplitInput(
                category_id=s.category_id,
                amount_minor=s.amount_minor,
                note=s.note,
            )
            for s in payload.splits
        ]
        if payload.splits is not None
        else None
    )
    txn = await transaction_service.update_transaction(
        user_id=current_user.id,
        transaction_id=transaction_id,
        wallet_id=payload.wallet_id,
        amount_minor=payload.amount_minor,
        txn_type=payload.type,
        category_id=payload.category_id,
        clear_category=payload.clear_category,
        merchant_raw=payload.merchant_raw,
        description=payload.description,
        occurred_at=payload.occurred_at,
        tags=payload.tags,
        splits=splits,
    )
    return TransactionResponse.model_validate(txn)


@router.delete(
    "/{transaction_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a transaction (deletes both legs if it is a transfer)",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def delete_transaction(
    transaction_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    transaction_service: Annotated[TransactionService, Depends(get_transaction_service)],
) -> Response:
    await transaction_service.delete_transaction(
        user_id=current_user.id, transaction_id=transaction_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
