"""Demo households: savings rate, funded wallets, and transfers that only move money."""

from __future__ import annotations

import hashlib
from datetime import date

import pytest
from ml.data.household import (
    SimulatedTransfer,
    closing_balances,
    plan_transfers,
    policy_for,
)
from ml.data.simulator import Persona, SimulatedTransaction, generate_transactions

SEEDS = (42, 7, 11, 77, 2026)
#: Windows that hold two, three and four paydays, with and without the festival season.
STARTS = (date(2026, 1, 1), date(2026, 2, 1), date(2026, 7, 2), date(2026, 9, 14))


def _household(
    persona: Persona, start: date, seed: int, days: int = 90
) -> tuple[list[SimulatedTransaction], list[SimulatedTransfer]]:
    rows = generate_transactions(persona=persona, days=days, start_date=start, seed=seed)
    return rows, plan_transfers(rows, persona=persona, seed=seed)


def _opening(persona: Persona) -> dict[str, int]:
    # UPI and cash start empty: the plan must hold for any opening balance.
    return {
        "bank": policy_for(persona).bank_opening_minor,
        "upi": 0,
        "cash": 0,
        "credit_card": 0,
    }


def _net(rows: list[SimulatedTransaction]) -> tuple[int, int]:
    income = sum(r.amount_minor for r in rows if r.txn_type == "income")
    return income, sum(r.amount_minor for r in rows if r.txn_type == "expense")


@pytest.mark.parametrize(
    ("persona", "digest"),
    [
        (Persona.STUDENT, "67863e913de1566d"),
        (Persona.SALARIED, "eb154c68323772a1"),
        (Persona.FREELANCER, "a8389e57f6225aec"),
    ],
)
def test_evaluation_personas_are_unchanged(persona: Persona, digest: str) -> None:
    """The published anomaly, direction and forecast evaluations are computed on these streams."""
    rows = generate_transactions(persona=persona, days=180, start_date=date(2026, 8, 1), seed=42)
    assert hashlib.sha256(repr(rows).encode()).hexdigest().startswith(digest)


@pytest.mark.parametrize("start", STARTS)
@pytest.mark.parametrize("seed", SEEDS)
def test_balanced_household_never_overdraws_a_wallet(seed: int, start: date) -> None:
    rows, transfers = _household(Persona.BALANCED, start, seed)
    _, lowest = closing_balances(rows, transfers, _opening(Persona.BALANCED))
    assert min(lowest["bank"], lowest["upi"], lowest["cash"]) >= 0, lowest


def test_balanced_household_saves_a_realistic_share_of_its_income() -> None:
    """Mean over whole quarters and seeds; single runs spread around it."""
    rates: list[float] = []
    quarters = ((date(2026, 1, 1), 90), (date(2026, 4, 1), 91), (date(2026, 10, 1), 92))
    for seed in range(12):
        for start, days in quarters:
            rows, _ = _household(Persona.BALANCED, start, seed, days)
            income, spent = _net(rows)
            rates.append((income - spent) / income * 100)
    mean = sum(rates) / len(rates)
    assert 14 <= mean <= 22, mean
    assert sum(10 <= r <= 25 for r in rates) / len(rates) >= 0.7, sorted(rates)


@pytest.mark.parametrize("seed", SEEDS)
def test_stretched_household_spends_more_than_it_earns_and_overdraws(seed: int) -> None:
    rows, transfers = _household(Persona.STRETCHED, date(2026, 9, 14), seed)
    income, spent = _net(rows)
    assert spent > income
    closing, _ = closing_balances(rows, transfers, _opening(Persona.STRETCHED))
    assert closing["upi"] < 0


@pytest.mark.parametrize("persona", list(Persona))
def test_transfers_never_change_net_worth(persona: Persona) -> None:
    rows, transfers = _household(persona, date(2026, 9, 14), 42)
    rows = [r for r in rows if r.wallet_type != "savings"]
    opening = {**_opening(persona), "credit_card": 0}
    with_transfers, _ = closing_balances(rows, transfers, opening)
    without, _ = closing_balances(rows, [], opening)
    assert transfers
    assert with_transfers != without
    assert sum(with_transfers.values()) == sum(without.values())


def test_the_plan_covers_all_three_kinds_of_movement_and_is_deterministic() -> None:
    rows, transfers = _household(Persona.BALANCED, date(2026, 9, 14), 42)
    assert {t.kind for t in transfers} == {"upi_top_up", "atm_withdrawal", "card_payment"}
    assert all(t.amount_minor > 0 and t.from_wallet == "bank" for t in transfers)
    assert len({t.external_id for t in transfers}) == len(transfers)
    assert plan_transfers(rows, persona=Persona.BALANCED, seed=42) == transfers


def test_the_card_bill_pays_the_balance_on_the_first_of_the_month() -> None:
    rows, transfers = _household(Persona.BALANCED, date(2026, 9, 1), 42)
    bills = [t for t in transfers if t.kind == "card_payment"]
    assert [t.occurred_at.date() for t in bills] == [date(2026, 10, 12), date(2026, 11, 12)]
    september = sum(
        r.amount_minor
        for r in rows
        if r.wallet_type == "credit_card" and r.occurred_at.date() < date(2026, 10, 1)
    )
    assert bills[0].amount_minor == september


def test_a_transfer_needs_money_in_the_bank() -> None:
    rows, _ = _household(Persona.BALANCED, date(2026, 9, 2), 42, days=20)  # no payday inside
    assert plan_transfers(rows, persona=Persona.BALANCED, bank_opening_minor=0) == []
