from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from lumen_api.api.deps import get_current_user, get_wallet_service
from lumen_api.api.schemas import (
    ErrorResponse,
    TransferPreviewResponse,
    TransferRequest,
    TransferResponse,
    WalletBalanceHistoryResponse,
    WalletCreateRequest,
    WalletResponse,
    WalletUpdateRequest,
)
from lumen_api.domain.entities import User
from lumen_api.services.wallet_service import WalletService

router = APIRouter(prefix="/api/v1/wallets", tags=["wallets"])


@router.get(
    "",
    response_model=list[WalletResponse],
    summary="List user wallets with ledger-computed balances",
    responses={401: {"model": ErrorResponse}},
)
async def list_wallets(
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
) -> list[WalletResponse]:
    wallets = await wallet_service.list_wallets(
        user_id=current_user.id, timezone=current_user.timezone
    )
    return [WalletResponse.model_validate(w) for w in wallets]


# Declared before "/{wallet_id}", which would otherwise match this path.
@router.get(
    "/balance-history",
    response_model=list[WalletBalanceHistoryResponse],
    summary="End-of-day balances of every wallet",
    responses={401: {"model": ErrorResponse}},
)
async def list_balance_history(
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
    days: Annotated[int, Query(ge=2, le=366)] = 30,
) -> list[WalletBalanceHistoryResponse]:
    history = await wallet_service.balance_history(
        user_id=current_user.id, timezone=current_user.timezone, days=days
    )
    return [WalletBalanceHistoryResponse.model_validate(h) for h in history]


@router.post(
    "",
    response_model=WalletResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new wallet",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def create_wallet(
    payload: WalletCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
) -> WalletResponse:
    wallet = await wallet_service.create_wallet(
        user_id=current_user.id,
        name=payload.name,
        wallet_type=payload.type,
        currency=payload.currency,
        opening_balance_minor=payload.opening_balance_minor,
        credit_limit_minor=payload.credit_limit_minor,
        allow_overdraft=payload.allow_overdraft,
        account_last4=payload.account_last4,
    )
    return WalletResponse.model_validate(wallet)


@router.get(
    "/{wallet_id}",
    response_model=WalletResponse,
    summary="Get wallet details with computed balance and credit utilisation",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def get_wallet(
    wallet_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
) -> WalletResponse:
    wallet = await wallet_service.get_wallet(
        user_id=current_user.id, wallet_id=wallet_id, timezone=current_user.timezone
    )
    return WalletResponse.model_validate(wallet)


@router.get(
    "/{wallet_id}/balance-history",
    response_model=WalletBalanceHistoryResponse,
    summary="End-of-day balances of one wallet",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def get_balance_history(
    wallet_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
    days: Annotated[int, Query(ge=2, le=366)] = 90,
) -> WalletBalanceHistoryResponse:
    [history] = await wallet_service.balance_history(
        user_id=current_user.id, timezone=current_user.timezone, days=days, wallet_id=wallet_id
    )
    return WalletBalanceHistoryResponse.model_validate(history)


@router.patch(
    "/{wallet_id}",
    response_model=WalletResponse,
    summary="Update wallet attributes",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def update_wallet(
    wallet_id: UUID,
    payload: WalletUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
) -> WalletResponse:
    wallet = await wallet_service.update_wallet(
        user_id=current_user.id,
        wallet_id=wallet_id,
        name=payload.name,
        credit_limit_minor=payload.credit_limit_minor,
        clear_credit_limit=payload.clear_credit_limit,
        is_archived=payload.is_archived,
        allow_overdraft=payload.allow_overdraft,
        account_last4=payload.account_last4,
        timezone=current_user.timezone,
    )
    return WalletResponse.model_validate(wallet)


@router.delete(
    "/{wallet_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a wallet",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def delete_wallet(
    wallet_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
) -> Response:
    await wallet_service.delete_wallet(user_id=current_user.id, wallet_id=wallet_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{wallet_id}/transfer/preview",
    response_model=TransferPreviewResponse,
    summary="Preview wallet balances before and after a transfer",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def preview_transfer(
    wallet_id: UUID,
    payload: TransferRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
) -> TransferPreviewResponse:
    preview = await wallet_service.preview_transfer(
        user_id=current_user.id,
        from_wallet_id=wallet_id,
        to_wallet_id=payload.to_wallet_id,
        amount_minor=payload.amount_minor,
    )
    return TransferPreviewResponse.model_validate(preview)


@router.post(
    "/{wallet_id}/transfer",
    response_model=TransferResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute an atomic transfer between two wallets",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def execute_transfer(
    wallet_id: UUID,
    payload: TransferRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    wallet_service: Annotated[WalletService, Depends(get_wallet_service)],
) -> TransferResponse:
    result = await wallet_service.execute_transfer(
        user_id=current_user.id,
        from_wallet_id=wallet_id,
        to_wallet_id=payload.to_wallet_id,
        amount_minor=payload.amount_minor,
        occurred_at=payload.occurred_at,
        description=payload.description,
    )
    return TransferResponse.model_validate(result)
