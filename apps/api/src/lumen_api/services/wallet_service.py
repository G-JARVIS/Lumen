from datetime import UTC, datetime
from uuid import UUID

from lumen_api.domain.entities import (
    TransferPreview,
    TransferResult,
    Wallet,
    WalletType,
    WalletWithBalance,
)
from lumen_api.domain.errors import NotFoundError, ValidationError
from lumen_api.domain.repositories import TransactionRepository, WalletRepository


def compute_wallet_with_balance(wallet: Wallet, ledger_sum_minor: int) -> WalletWithBalance:
    """Compute current balance and credit-card utilisation from opening balance + signed ledger."""
    balance_minor = wallet.opening_balance_minor + ledger_sum_minor
    available_credit_minor: int | None = None
    credit_utilization_percent: float | None = None

    if (
        wallet.type == WalletType.CREDIT_CARD
        and wallet.credit_limit_minor is not None
        and wallet.credit_limit_minor > 0
    ):
        used_minor = max(0, -balance_minor)
        available_credit_minor = wallet.credit_limit_minor - used_minor
        credit_utilization_percent = round((used_minor / wallet.credit_limit_minor) * 100.0, 2)

    return WalletWithBalance(
        id=wallet.id,
        user_id=wallet.user_id,
        name=wallet.name,
        type=wallet.type,
        currency=wallet.currency,
        opening_balance_minor=wallet.opening_balance_minor,
        credit_limit_minor=wallet.credit_limit_minor,
        is_archived=wallet.is_archived,
        balance_minor=balance_minor,
        available_credit_minor=available_credit_minor,
        credit_utilization_percent=credit_utilization_percent,
        created_at=wallet.created_at,
        updated_at=wallet.updated_at,
    )


class WalletService:
    """Application service for user-scoped wallet operations and atomic transfers."""

    def __init__(
        self,
        *,
        wallet_repo: WalletRepository,
        transaction_repo: TransactionRepository | None = None,
    ) -> None:
        self._wallets = wallet_repo
        self._transactions = transaction_repo

    async def list_wallets(self, *, user_id: UUID) -> list[WalletWithBalance]:
        wallets = await self._wallets.list_for_user(user_id)
        ledger_sums = await self._wallets.get_signed_ledger_sums(user_id)
        return [compute_wallet_with_balance(w, ledger_sums.get(w.id, 0)) for w in wallets]

    async def get_wallet(self, *, user_id: UUID, wallet_id: UUID) -> WalletWithBalance:
        wallet = await self._wallets.get_for_user(user_id, wallet_id)
        if wallet is None:
            raise NotFoundError(
                code="WALLET_NOT_FOUND",
                message="Wallet not found.",
            )
        ledger_sum = await self._wallets.get_signed_ledger_sum(user_id, wallet_id)
        return compute_wallet_with_balance(wallet, ledger_sum)

    async def create_wallet(
        self,
        *,
        user_id: UUID,
        name: str,
        wallet_type: WalletType,
        currency: str = "INR",
        opening_balance_minor: int = 0,
        credit_limit_minor: int | None = None,
    ) -> WalletWithBalance:
        if credit_limit_minor is not None and credit_limit_minor < 0:
            raise ValidationError(
                code="WALLET_INVALID_CREDIT_LIMIT",
                message="Credit limit must be non-negative.",
            )
        wallet = await self._wallets.create_for_user(
            user_id=user_id,
            name=name.strip(),
            wallet_type=wallet_type,
            currency=currency.upper(),
            opening_balance_minor=opening_balance_minor,
            credit_limit_minor=credit_limit_minor,
        )
        return compute_wallet_with_balance(wallet, 0)

    async def update_wallet(
        self,
        *,
        user_id: UUID,
        wallet_id: UUID,
        name: str | None = None,
        credit_limit_minor: int | None = None,
        clear_credit_limit: bool = False,
        is_archived: bool | None = None,
    ) -> WalletWithBalance:
        if credit_limit_minor is not None and credit_limit_minor < 0:
            raise ValidationError(
                code="WALLET_INVALID_CREDIT_LIMIT",
                message="Credit limit must be non-negative.",
            )
        cleaned_name = name.strip() if name is not None else None
        if cleaned_name is not None and not cleaned_name:
            raise ValidationError(
                code="WALLET_INVALID_NAME",
                message="Wallet name cannot be empty.",
            )
        wallet = await self._wallets.update_for_user(
            user_id=user_id,
            wallet_id=wallet_id,
            name=cleaned_name,
            credit_limit_minor=credit_limit_minor,
            clear_credit_limit=clear_credit_limit,
            is_archived=is_archived,
        )
        if wallet is None:
            raise NotFoundError(
                code="WALLET_NOT_FOUND",
                message="Wallet not found.",
            )
        ledger_sum = await self._wallets.get_signed_ledger_sum(user_id, wallet_id)
        return compute_wallet_with_balance(wallet, ledger_sum)

    async def delete_wallet(self, *, user_id: UUID, wallet_id: UUID) -> None:
        deleted = await self._wallets.delete_for_user(user_id, wallet_id)
        if not deleted:
            raise NotFoundError(
                code="WALLET_NOT_FOUND",
                message="Wallet not found.",
            )

    async def _validate_transfer_wallets(
        self,
        *,
        user_id: UUID,
        from_wallet_id: UUID,
        to_wallet_id: UUID,
        amount_minor: int,
    ) -> tuple[WalletWithBalance, WalletWithBalance]:
        if amount_minor <= 0:
            raise ValidationError(
                code="TRANSFER_INVALID_AMOUNT",
                message="Transfer amount must be positive.",
            )
        if from_wallet_id == to_wallet_id:
            raise ValidationError(
                code="TRANSFER_SAME_WALLET",
                message="Source and destination wallets must be different.",
            )
        from_wallet = await self.get_wallet(user_id=user_id, wallet_id=from_wallet_id)
        to_wallet = await self.get_wallet(user_id=user_id, wallet_id=to_wallet_id)
        if from_wallet.currency != to_wallet.currency:
            raise ValidationError(
                code="TRANSFER_CURRENCY_MISMATCH",
                message="Transfers between wallets with different currencies are not supported.",
            )
        return from_wallet, to_wallet

    async def preview_transfer(
        self,
        *,
        user_id: UUID,
        from_wallet_id: UUID,
        to_wallet_id: UUID,
        amount_minor: int,
    ) -> TransferPreview:
        from_wallet, to_wallet = await self._validate_transfer_wallets(
            user_id=user_id,
            from_wallet_id=from_wallet_id,
            to_wallet_id=to_wallet_id,
            amount_minor=amount_minor,
        )
        return TransferPreview(
            from_wallet_id=from_wallet.id,
            to_wallet_id=to_wallet.id,
            amount_minor=amount_minor,
            currency=from_wallet.currency,
            from_balance_before_minor=from_wallet.balance_minor,
            from_balance_after_minor=from_wallet.balance_minor - amount_minor,
            to_balance_before_minor=to_wallet.balance_minor,
            to_balance_after_minor=to_wallet.balance_minor + amount_minor,
        )

    async def execute_transfer(
        self,
        *,
        user_id: UUID,
        from_wallet_id: UUID,
        to_wallet_id: UUID,
        amount_minor: int,
        occurred_at: datetime | None = None,
        description: str | None = None,
    ) -> TransferResult:
        if self._transactions is None:
            raise RuntimeError("TransactionRepository is required to execute transfers.")

        from_wallet, to_wallet = await self._validate_transfer_wallets(
            user_id=user_id,
            from_wallet_id=from_wallet_id,
            to_wallet_id=to_wallet_id,
            amount_minor=amount_minor,
        )
        effective_at = occurred_at or datetime.now(UTC)
        group_id, outflow, inflow = await self._transactions.create_transfer(
            user_id=user_id,
            from_wallet_id=from_wallet_id,
            to_wallet_id=to_wallet_id,
            amount_minor=amount_minor,
            occurred_at=effective_at,
            description=description,
        )
        return TransferResult(
            transfer_group_id=group_id,
            outflow_transaction=outflow,
            inflow_transaction=inflow,
            from_balance_after_minor=from_wallet.balance_minor - amount_minor,
            to_balance_after_minor=to_wallet.balance_minor + amount_minor,
        )
