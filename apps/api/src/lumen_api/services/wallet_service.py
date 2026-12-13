from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from lumen_api.domain.audit import AuditAction, AuditActor
from lumen_api.domain.entities import (
    BalancePoint,
    TransferPreview,
    TransferResult,
    Wallet,
    WalletBalanceHistory,
    WalletType,
    WalletWithBalance,
)
from lumen_api.domain.errors import NotFoundError, ValidationError
from lumen_api.domain.repositories import TransactionRepository, WalletRepository
from lumen_api.domain.wallet_rules import overdraft_blocked, shortfall_minor, wallet_position
from lumen_api.services.audit_service import AuditTrail
from lumen_api.services.timezones import local_date, local_days_window_utc, resolve_timezone


def compute_wallet_with_balance(
    wallet: Wallet, ledger_sum_minor: int, month_flows: tuple[int, int] = (0, 0)
) -> WalletWithBalance:
    """Current balance and what it means (see ``domain/wallet_rules.py``)."""
    balance_minor = wallet.opening_balance_minor + ledger_sum_minor
    position = wallet_position(wallet.type, balance_minor, wallet.credit_limit_minor)
    is_card = wallet.type == WalletType.CREDIT_CARD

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
        available_credit_minor=position.available_minor if is_card else None,
        credit_utilization_percent=position.utilization_percent,
        created_at=wallet.created_at,
        updated_at=wallet.updated_at,
        allow_overdraft=wallet.allow_overdraft,
        account_last4=wallet.account_last4,
        available_minor=position.available_minor,
        outstanding_minor=position.outstanding_minor,
        over_limit_minor=position.over_limit_minor,
        is_overdrawn=position.is_overdrawn,
        month_in_minor=month_flows[0],
        month_out_minor=month_flows[1],
    )


def is_blocked(wallet: WalletWithBalance, balance_after_minor: int) -> bool:
    return overdraft_blocked(
        allow_overdraft=wallet.allow_overdraft,
        wallet_type=wallet.type,
        credit_limit_minor=wallet.credit_limit_minor,
        balance_before_minor=wallet.balance_minor,
        balance_after_minor=balance_after_minor,
    )


def ensure_not_blocked(wallet: WalletWithBalance, balance_after_minor: int) -> None:
    """Refuse a change that would overdraw a wallet set to no-overdraft."""
    if not is_blocked(wallet, balance_after_minor):
        return
    limit = "over its limit" if wallet.type == WalletType.CREDIT_CARD else "below zero"
    raise ValidationError(
        code="WALLET_OVERDRAFT_BLOCKED",
        message=(
            f"{wallet.name} is set to never go {limit}, and this would do that. "
            "Use a smaller amount, or allow it in the wallet's settings."
        ),
    )


class WalletService:
    """Application service for user-scoped wallet operations and atomic transfers."""

    def __init__(
        self,
        *,
        wallet_repo: WalletRepository,
        transaction_repo: TransactionRepository | None = None,
        audit: AuditTrail | None = None,
    ) -> None:
        self._audit = audit
        self._wallets = wallet_repo
        self._transactions = transaction_repo

    async def _month_flows(
        self, user_id: UUID, timezone: str | None
    ) -> dict[UUID, tuple[int, int]]:
        """This month's money in and out per wallet; empty when no timezone is given."""
        if timezone is None:
            return {}
        tz = resolve_timezone(timezone)
        today = datetime.now(tz).date()
        start_utc, end_utc = local_days_window_utc(today.replace(day=1), today, tz)
        return await self._wallets.get_flows(user_id, start_utc=start_utc, end_utc=end_utc)

    async def list_wallets(
        self, *, user_id: UUID, timezone: str | None = None
    ) -> list[WalletWithBalance]:
        """Every wallet with its balance. Pass the user's ``timezone`` to fill in this month's
        money in and out."""
        wallets = await self._wallets.list_for_user(user_id)
        ledger_sums = await self._wallets.get_signed_ledger_sums(user_id)
        flows = await self._month_flows(user_id, timezone)
        return [
            compute_wallet_with_balance(w, ledger_sums.get(w.id, 0), flows.get(w.id, (0, 0)))
            for w in wallets
        ]

    async def net_worth(self, *, user_id: UUID) -> int:
        return sum(
            w.balance_minor for w in await self.list_wallets(user_id=user_id) if not w.is_archived
        )

    async def balance_history(
        self,
        *,
        user_id: UUID,
        timezone: str | None,
        days: int,
        wallet_id: UUID | None = None,
    ) -> list[WalletBalanceHistory]:
        """End-of-day balances for the last ``days`` local days, for one wallet or all of them.

        Worked back from the current balance, so the last point is the balance the wallet shows
        (unless it has rows dated in the future).
        """
        wallets = (
            [await self.get_wallet(user_id=user_id, wallet_id=wallet_id)]
            if wallet_id is not None
            else await self.list_wallets(user_id=user_id)
        )
        tz = resolve_timezone(timezone)
        today = datetime.now(tz).date()
        first_day = today - timedelta(days=days - 1)
        start_utc, _ = local_days_window_utc(first_day, today, tz)
        net: defaultdict[UUID, defaultdict[date, int]] = defaultdict(lambda: defaultdict(int))
        for wid, occurred_at, signed in await self._wallets.list_signed_entries(
            user_id, start_utc=start_utc, wallet_id=wallet_id
        ):
            net[wid][local_date(occurred_at, tz)] += signed
        out: list[WalletBalanceHistory] = []
        for w in wallets:
            balance = w.balance_minor - sum(net[w.id].values())
            points: list[BalancePoint] = []
            for offset in range(days):
                day = first_day + timedelta(days=offset)
                balance += net[w.id].get(day, 0)
                points.append(BalancePoint(day=day, balance_minor=balance))
            out.append(WalletBalanceHistory(wallet_id=w.id, points=points))
        return out

    async def get_wallet(
        self, *, user_id: UUID, wallet_id: UUID, timezone: str | None = None
    ) -> WalletWithBalance:
        wallet = await self._wallets.get_for_user(user_id, wallet_id)
        if wallet is None:
            raise NotFoundError(
                code="WALLET_NOT_FOUND",
                message="Wallet not found.",
            )
        ledger_sum = await self._wallets.get_signed_ledger_sum(user_id, wallet_id)
        flows = await self._month_flows(user_id, timezone)
        return compute_wallet_with_balance(wallet, ledger_sum, flows.get(wallet_id, (0, 0)))

    async def create_wallet(
        self,
        *,
        user_id: UUID,
        name: str,
        wallet_type: WalletType,
        currency: str = "INR",
        opening_balance_minor: int = 0,
        credit_limit_minor: int | None = None,
        allow_overdraft: bool = True,
        account_last4: str | None = None,
    ) -> WalletWithBalance:
        if credit_limit_minor is not None and credit_limit_minor < 0:
            raise ValidationError(
                code="WALLET_INVALID_CREDIT_LIMIT",
                message="Credit limit must be non-negative.",
            )
        if not name.strip():
            raise ValidationError(
                code="WALLET_INVALID_NAME",
                message="Wallet name cannot be empty.",
            )
        wallet = await self._wallets.create_for_user(
            user_id=user_id,
            name=name.strip(),
            wallet_type=wallet_type,
            currency=currency.upper(),
            opening_balance_minor=opening_balance_minor,
            credit_limit_minor=credit_limit_minor,
            allow_overdraft=allow_overdraft,
            account_last4=account_last4 or None,
        )
        if self._audit is not None:
            await self._audit.record(
                AuditAction.WALLET_CREATED,
                actor=AuditActor.USER,
                target_type="wallet",
                target_id=wallet.id,
                user_id=user_id,
                metadata={"wallet_type": wallet.type.value},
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
        allow_overdraft: bool | None = None,
        account_last4: str | None = None,
        timezone: str | None = None,
    ) -> WalletWithBalance:
        """Update the given fields; an empty ``account_last4`` clears it."""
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
        before = await self._wallets.get_for_user(user_id, wallet_id)
        wallet = await self._wallets.update_for_user(
            user_id=user_id,
            wallet_id=wallet_id,
            name=cleaned_name,
            credit_limit_minor=credit_limit_minor,
            clear_credit_limit=clear_credit_limit,
            is_archived=is_archived,
            allow_overdraft=allow_overdraft,
            account_last4=account_last4,
        )
        if wallet is None:
            raise NotFoundError(
                code="WALLET_NOT_FOUND",
                message="Wallet not found.",
            )
        if (
            self._audit is not None
            and before is not None
            and before.is_archived != wallet.is_archived
        ):
            await self._audit.record(
                AuditAction.WALLET_ARCHIVED if wallet.is_archived else AuditAction.WALLET_RESTORED,
                actor=AuditActor.USER,
                target_type="wallet",
                target_id=wallet_id,
                user_id=user_id,
            )
        return await self.get_wallet(user_id=user_id, wallet_id=wallet_id, timezone=timezone)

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
        lock: bool = False,
    ) -> tuple[WalletWithBalance, WalletWithBalance]:
        """Both wallets with their balances. ``lock`` keeps those balances true until the caller's
        write commits."""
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
        if lock:
            await self._wallets.lock_for_user(user_id, [from_wallet_id, to_wallet_id])
        from_wallet = await self.get_wallet(user_id=user_id, wallet_id=from_wallet_id)
        to_wallet = await self.get_wallet(user_id=user_id, wallet_id=to_wallet_id)
        if from_wallet.currency != to_wallet.currency:
            raise ValidationError(
                code="TRANSFER_CURRENCY_MISMATCH",
                message="Transfers between wallets with different currencies are not supported.",
            )
        archived = next((w for w in (from_wallet, to_wallet) if w.is_archived), None)
        if archived is not None:
            raise ValidationError(
                code="TRANSFER_WALLET_ARCHIVED",
                message=f"{archived.name} is archived. Restore it to move money in or out of it.",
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
        after = from_wallet.balance_minor - amount_minor
        return TransferPreview(
            from_wallet_id=from_wallet.id,
            to_wallet_id=to_wallet.id,
            amount_minor=amount_minor,
            currency=from_wallet.currency,
            from_balance_before_minor=from_wallet.balance_minor,
            from_balance_after_minor=after,
            to_balance_before_minor=to_wallet.balance_minor,
            to_balance_after_minor=to_wallet.balance_minor + amount_minor,
            shortfall_minor=shortfall_minor(from_wallet.available_minor, amount_minor),
            blocked=is_blocked(from_wallet, after),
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
            lock=True,
        )
        ensure_not_blocked(from_wallet, from_wallet.balance_minor - amount_minor)
        net_worth_before = await self.net_worth(user_id=user_id)
        effective_at = occurred_at or datetime.now(UTC)
        group_id, outflow, inflow = await self._transactions.create_transfer(
            user_id=user_id,
            from_wallet_id=from_wallet_id,
            to_wallet_id=to_wallet_id,
            amount_minor=amount_minor,
            occurred_at=effective_at,
            description=description,
        )
        if self._audit is not None:
            await self._audit.record(
                AuditAction.WALLET_TRANSFERRED,
                actor=AuditActor.USER,
                target_type="transfer",
                target_id=group_id,
                user_id=user_id,
                metadata={
                    "from_wallet_id": str(from_wallet_id),
                    "to_wallet_id": str(to_wallet_id),
                },
            )
        return TransferResult(
            transfer_group_id=group_id,
            outflow_transaction=outflow,
            inflow_transaction=inflow,
            from_balance_after_minor=from_wallet.balance_minor - amount_minor,
            to_balance_after_minor=to_wallet.balance_minor + amount_minor,
            net_worth_before_minor=net_worth_before,
            # Read back from the ledger rather than assumed equal.
            net_worth_after_minor=await self.net_worth(user_id=user_id),
        )
