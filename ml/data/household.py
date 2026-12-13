"""Money movement between a simulated household's own wallets.

The simulator spends from UPI, cash and a credit card but pays the salary into the bank, so
without this step UPI and cash only ever go down and the card is never paid. ``plan_transfers``
walks the simulated transactions in time order and adds what a real account holder does:

- **UPI top-ups** from the bank: every Monday, and whenever a payment would not be covered;
- **ATM withdrawals** (bank to cash) when a cash payment would not be covered;
- a **credit-card bill payment** once a month for the balance on the first of that month.

A transfer moves money and never creates it: one amount leaves one wallet and enters another, so
the sum of all balances is the same before and after. The plan is a pure function of its inputs
(no randomness), and it starts UPI and cash from zero, so it holds for any non-negative opening
balance and for a second run on top of an earlier one. Amounts are integer paise.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from ml.data.simulator import Persona

_LEAD = timedelta(minutes=4)


class SpendingRow(Protocol):
    """What the planner needs from a simulated or replayed row."""

    @property
    def occurred_at(self) -> datetime: ...
    @property
    def amount_minor(self) -> int: ...
    @property
    def txn_type(self) -> str: ...
    @property
    def wallet_type(self) -> str: ...


@dataclass(frozen=True, slots=True)
class SimulatedTransfer:
    """One movement between two of the user's own wallets (stored as two linked ledger rows)."""

    occurred_at: datetime
    amount_minor: int
    from_wallet: str
    to_wallet: str
    kind: str  # "upi_top_up" | "atm_withdrawal" | "card_payment"
    description: str
    external_id: str


@dataclass(frozen=True, slots=True)
class HouseholdPolicy:
    """How a household moves money. Amounts in paise."""

    #: Bank balance before the first simulated day.
    bank_opening_minor: int
    upi_target_minor: int
    #: Top up again when a UPI or cash payment is not covered (False: only the Monday top-up).
    cover_shortfalls: bool
    atm_step_minor: int
    card_payment_day: int
    #: Share of the card's balance paid each month, in percent.
    card_payment_percent: int


_COVERED = HouseholdPolicy(
    bank_opening_minor=15_000_000,
    upi_target_minor=1_000_000,
    cover_shortfalls=True,
    atm_step_minor=200_000,
    card_payment_day=12,
    card_payment_percent=100,
)
_POLICIES: dict[Persona, HouseholdPolicy] = {
    # Tops UPI up by a fixed small amount and pays only the card's minimum due.
    Persona.STRETCHED: HouseholdPolicy(
        bank_opening_minor=4_500_000,
        upi_target_minor=500_000,
        cover_shortfalls=False,
        atm_step_minor=100_000,
        card_payment_day=12,
        card_payment_percent=10,
    ),
}

_ROUND = 50_000  # people move round sums: multiples of 500 rupees


def _round_up(amount: int) -> int:
    return -(-amount // _ROUND) * _ROUND


def policy_for(persona: Persona | str) -> HouseholdPolicy:
    return _POLICIES.get(Persona(persona), _COVERED)


def plan_transfers(
    rows: Sequence[SpendingRow],
    *,
    persona: Persona | str = Persona.BALANCED,
    seed: int = 42,
    bank_opening_minor: int | None = None,
) -> list[SimulatedTransfer]:
    """The transfers this household makes around ``rows``, oldest first.

    A transfer happens only if the bank can fund it, so a household that overspends ends up with
    an overdrawn wallet rather than with invented money.
    """
    policy = policy_for(persona)
    opening = policy.bank_opening_minor if bank_opening_minor is None else bank_opening_minor
    balances = {"bank": opening, "upi": 0, "cash": 0, "credit_card": 0}
    out: list[SimulatedTransfer] = []
    ordered = sorted(rows, key=lambda r: r.occurred_at)
    if not ordered:
        return out

    def move(kind: str, to: str, amount: int, at: datetime, description: str) -> None:
        if amount <= 0 or amount > balances["bank"]:
            return
        digest = hashlib.sha256(
            f"{seed}:{kind}:{at.isoformat()}:{amount}:{len(out)}".encode()
        ).hexdigest()[:12]
        balances["bank"] -= amount
        balances[to] += amount
        out.append(
            SimulatedTransfer(
                occurred_at=at,
                amount_minor=amount,
                from_wallet="bank",
                to_wallet=to,
                kind=kind,
                description=description,
                external_id=f"xfer-{digest}",
            )
        )

    def start_of_day(day: date) -> None:
        nonlocal card_bill
        if day.day == 1:
            card_bill = max(-balances["credit_card"], 0)
        if day.weekday() == 0:
            wanted = (
                policy.upi_target_minor - balances["upi"]
                if policy.cover_shortfalls
                else policy.upi_target_minor
            )
            if wanted > 0:
                move("upi_top_up", "upi", _round_up(wanted), _at(day, 0, 5), "UPI top-up")
        if day.day == policy.card_payment_day and card_bill > 0:
            due = (card_bill * policy.card_payment_percent) // 100
            move("card_payment", "credit_card", due, _at(day, 0, 10), "Credit card bill payment")
            card_bill = 0

    card_bill = 0
    day = ordered[0].occurred_at.date()
    start_of_day(day)
    for row in ordered:
        while day < row.occurred_at.date():
            day += timedelta(days=1)
            start_of_day(day)
        wallet = row.wallet_type if row.wallet_type in balances else "bank"
        if row.txn_type == "income":
            balances[wallet] += row.amount_minor
            continue
        short = row.amount_minor - balances[wallet]
        if wallet == "upi" and short > 0 and policy.cover_shortfalls:
            move(
                "upi_top_up",
                "upi",
                _round_up(short + policy.upi_target_minor // 2),
                row.occurred_at - _LEAD,
                "UPI top-up",
            )
        if wallet == "cash" and short > 0 and (policy.cover_shortfalls or balances["cash"] <= 0):
            steps = -(-short // policy.atm_step_minor)
            amount = policy.atm_step_minor * (steps if policy.cover_shortfalls else 1)
            move("atm_withdrawal", "cash", amount, row.occurred_at - _LEAD, "ATM cash withdrawal")
        balances[wallet] -= row.amount_minor
    return out


def _at(day: date, hour: int, minute: int) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=UTC)


def closing_balances(
    rows: Iterable[SpendingRow],
    transfers: Iterable[SimulatedTransfer],
    opening: dict[str, int],
) -> tuple[dict[str, int], dict[str, int]]:
    """Replay everything on ``opening``: (closing balance, lowest balance) per wallet type."""
    balances = dict(opening)
    lowest = dict(opening)
    events: list[tuple[datetime, int, list[tuple[str, int]]]] = [
        (t.occurred_at, 0, [(t.from_wallet, -t.amount_minor), (t.to_wallet, t.amount_minor)])
        for t in transfers
    ]
    events += [
        (
            r.occurred_at,
            1,
            [(r.wallet_type, r.amount_minor if r.txn_type == "income" else -r.amount_minor)],
        )
        for r in rows
    ]
    for _, _, moves in sorted(events, key=lambda e: (e[0], e[1])):
        for wallet, delta in moves:
            balances[wallet] += delta
            lowest[wallet] = min(lowest[wallet], balances[wallet])
    return balances, lowest
