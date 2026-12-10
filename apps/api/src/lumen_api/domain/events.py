from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, TypeVar
from uuid import UUID

from lumen_api.domain.entities import TransactionType


@dataclass(frozen=True, slots=True)
class TransactionCreated:
    user_id: UUID
    transaction_id: UUID
    wallet_id: UUID
    amount_minor: int
    type: TransactionType
    category_id: UUID | None
    occurred_at: datetime
    split_category_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class TransactionUpdated:
    user_id: UUID
    transaction_id: UUID
    wallet_id: UUID
    amount_minor: int
    type: TransactionType
    category_id: UUID | None
    occurred_at: datetime
    split_category_ids: tuple[UUID, ...] = ()
    previous_category_id: UUID | None = None
    previous_occurred_at: datetime | None = None
    previous_split_category_ids: tuple[UUID, ...] = ()
    description_changed: bool = False


@dataclass(frozen=True, slots=True)
class TransactionDeleted:
    user_id: UUID
    transaction_id: UUID
    wallet_id: UUID
    amount_minor: int
    type: TransactionType
    category_id: UUID | None
    occurred_at: datetime
    split_category_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class TransactionCategorized:
    """Published after categorisation of a newly created transaction has completed.

    Downstream consumers that depend on the category (e.g. insight analysis) subscribe to
    this instead of TransactionCreated, so they never observe an uncategorised transaction.
    """

    user_id: UUID
    transaction_id: UUID
    type: TransactionType


@dataclass(frozen=True, slots=True)
class BudgetChanged:
    """Published after a budget is created, updated or deleted.

    Derived views that depend on budgets (e.g. the cached budget-risk forecast) subscribe to
    this so a new or edited limit is reflected immediately rather than after a cache TTL.
    """

    user_id: UUID
    budget_id: UUID


E = TypeVar("E")


class EventBus(Protocol):
    def subscribe(
        self,
        event_type: type[E],
        handler: Callable[[E], Awaitable[None]],
    ) -> None: ...

    async def publish(self, event: object) -> None: ...
