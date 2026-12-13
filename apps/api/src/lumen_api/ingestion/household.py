"""Turns the simulated household's transfers into linked raw rows (see ml/data/household.py)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from lumen_api.domain.entities import TransactionType, TransferDirection
from lumen_api.ingestion.base import RawTransaction


def transfer_legs(
    transfer: Any, *, tags: tuple[str, ...], occurred_at: datetime | None = None
) -> tuple[RawTransaction, RawTransaction]:
    """The outflow and inflow rows of one ``SimulatedTransfer``."""

    def leg(direction: TransferDirection, wallet: str) -> RawTransaction:
        return RawTransaction(
            occurred_at=occurred_at or transfer.occurred_at,
            amount_minor=transfer.amount_minor,
            txn_type=TransactionType.TRANSFER,
            description=transfer.description,
            wallet_hint=wallet,
            external_id=f"{transfer.external_id}:{direction.value}",
            tags=tags,
            direction=direction,
            transfer_ref=transfer.external_id,
        )

    return (
        leg(TransferDirection.OUTFLOW, transfer.from_wallet),
        leg(TransferDirection.INFLOW, transfer.to_wallet),
    )
