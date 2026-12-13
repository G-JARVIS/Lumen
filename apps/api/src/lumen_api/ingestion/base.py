from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from lumen_api.domain.entities import TransactionSource as TransactionSourceKind
from lumen_api.domain.entities import TransactionType, TransferDirection


@dataclass(frozen=True, slots=True)
class RawTransaction:
    """Adapter-produced raw transaction before normalisation and persistence.

    A transfer between two of the user's wallets is two raw rows of type TRANSFER, one OUTFLOW and
    one INFLOW, that share a ``transfer_ref``. Ingestion stores them linked, or not at all.
    """

    occurred_at: datetime
    amount_minor: int
    txn_type: TransactionType
    merchant_raw: str | None = None
    description: str | None = None
    wallet_hint: str | None = None
    category_hint: str | None = None
    external_id: str | None = None
    tags: tuple[str, ...] = ()
    direction: TransferDirection | None = None
    transfer_ref: str | None = None


class TransactionSource(Protocol):
    """Interface for all transaction ingestion adapters."""

    source_type: TransactionSourceKind

    def fetch(self) -> Iterable[RawTransaction]: ...
