"""The wallets a simulated household starts with.

Opening balances are sized so that the default ``balanced`` persona never takes a funded wallet
below zero over 90 days (tests/test_household_balances.py). The ``stretched`` persona starts with
less and has a lower card limit, because it exists to show overdrawn wallets and a card near or over
its limit.
"""

from dataclasses import dataclass

from lumen_api.domain.entities import WalletType

DEFAULT_PERSONA = "balanced"


@dataclass(frozen=True, slots=True)
class DemoWallet:
    name: str
    type: WalletType
    opening_balance_minor: int
    credit_limit_minor: int | None = None
    #: Made-up last digits, so the masked number has something to show.
    account_last4: str | None = None


_BALANCED: tuple[DemoWallet, ...] = (
    DemoWallet("HDFC Salary Account", WalletType.BANK, 15_000_000, account_last4="4821"),
    DemoWallet("Google Pay UPI", WalletType.UPI, 500_000),
    DemoWallet("Cash", WalletType.CASH, 200_000),
    DemoWallet("HDFC Credit Card", WalletType.CREDIT_CARD, 0, 15_000_000, "7730"),
)
_STRETCHED: tuple[DemoWallet, ...] = (
    DemoWallet("HDFC Salary Account", WalletType.BANK, 4_500_000, account_last4="4821"),
    DemoWallet("Google Pay UPI", WalletType.UPI, 200_000),
    DemoWallet("Cash", WalletType.CASH, 100_000),
    DemoWallet("HDFC Credit Card", WalletType.CREDIT_CARD, 0, 9_000_000, "7730"),
)


def demo_wallets(persona: str = DEFAULT_PERSONA) -> tuple[DemoWallet, ...]:
    return _STRETCHED if persona == "stretched" else _BALANCED
