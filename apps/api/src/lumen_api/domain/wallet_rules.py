"""What a wallet's balance means (pure rules, integer paise).

A balance is always ``opening + signed ledger``. For bank, savings, UPI and cash wallets a negative
balance means the wallet is overdrawn. For a credit card it is the normal state: the card is a
liability, and the negative part is the amount outstanding.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from lumen_api.domain.entities import WalletType


@dataclass(frozen=True, slots=True)
class WalletPosition:
    #: What can still be spent: the balance, or the unused credit. None: a card without a limit.
    available_minor: int | None
    #: Credit cards: the amount owed. 0 for every other type.
    outstanding_minor: int
    #: Credit cards: how far the amount owed is above the limit.
    over_limit_minor: int
    utilization_percent: float | None
    #: A bank, savings, UPI or cash wallet below zero.
    is_overdrawn: bool


def wallet_position(
    wallet_type: WalletType, balance_minor: int, credit_limit_minor: int | None
) -> WalletPosition:
    if wallet_type != WalletType.CREDIT_CARD:
        return WalletPosition(
            available_minor=max(balance_minor, 0),
            outstanding_minor=0,
            over_limit_minor=0,
            utilization_percent=None,
            is_overdrawn=balance_minor < 0,
        )
    owed = max(-balance_minor, 0)
    if not credit_limit_minor:  # no limit recorded, so nothing to measure against
        return WalletPosition(None, owed, 0, None, False)
    return WalletPosition(
        # Money paid in above what was owed can be spent on top of the limit.
        available_minor=max(credit_limit_minor + balance_minor, 0),
        outstanding_minor=owed,
        over_limit_minor=max(owed - credit_limit_minor, 0),
        utilization_percent=round(owed / credit_limit_minor * 100.0, 2),
        is_overdrawn=False,
    )


def shortfall_minor(available_minor: int | None, amount_minor: int) -> int:
    """How much of ``amount_minor`` the wallet does not have."""
    return 0 if available_minor is None else max(amount_minor - available_minor, 0)


def overdraft_blocked(
    *,
    allow_overdraft: bool,
    wallet_type: WalletType,
    credit_limit_minor: int | None,
    balance_before_minor: int,
    balance_after_minor: int,
) -> bool:
    """Whether a change must be refused because the wallet is set to no-overdraft.

    A change that improves the balance is never refused, even if it stays below the floor.
    """
    if allow_overdraft or balance_after_minor >= balance_before_minor:
        return False
    if wallet_type == WalletType.CREDIT_CARD:
        return bool(credit_limit_minor) and balance_after_minor < -(credit_limit_minor or 0)
    return balance_after_minor < 0


def assets_and_liabilities(balances_minor: Iterable[int]) -> tuple[int, int]:
    """(assets, liabilities), both non-negative; net worth is the first minus the second.

    Money owed is a liability whether it sits on a credit card or in an overdrawn account.
    """
    assets = liabilities = 0
    for balance in balances_minor:
        if balance >= 0:
            assets += balance
        else:
            liabilities -= balance
    return assets, liabilities
