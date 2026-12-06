from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from lumen_api.domain.entities import TransactionSource as TransactionSourceKind
from lumen_api.domain.entities import TransactionType


@dataclass(frozen=True, slots=True)
class RawTransaction:
    """Adapter-produced raw transaction before normalisation and persistence."""

    occurred_at: datetime
    amount_minor: int
    txn_type: TransactionType
    merchant_raw: str | None = None
    description: str | None = None
    wallet_hint: str | None = None
    category_hint: str | None = None
    external_id: str | None = None
    tags: tuple[str, ...] = ()


class TransactionSource(Protocol):
    """Interface for all transaction ingestion adapters."""

    source_type: TransactionSourceKind

    def fetch(self) -> Iterable[RawTransaction]: ...
