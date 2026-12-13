import sys
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

from lumen_api.domain.entities import TransactionSource as TransactionSourceKind
from lumen_api.domain.entities import TransactionType
from lumen_api.ingestion.base import RawTransaction
from lumen_api.ingestion.household import transfer_legs


def _ensure_repo_root_on_path() -> None:
    repo_root = Path(__file__).resolve().parents[4]
    if (repo_root / "ml").is_dir() and str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))


class SimulatorSource:
    """Adapter wrapping ml.data.simulator for deterministic demo transaction ingestion.

    Rows come in time order and include the household's own transfers (UPI top-ups, ATM
    withdrawals, the card bill), each as two linked legs.
    """

    source_type = TransactionSourceKind.SIMULATOR

    def __init__(
        self,
        *,
        persona: str = "balanced",
        days: int = 30,
        start_date: date | None = None,
        seed: int = 42,
    ) -> None:
        self._persona = persona
        self._days = days
        self._start_date = start_date
        self._seed = seed

    def fetch(self) -> Iterable[RawTransaction]:
        _ensure_repo_root_on_path()
        from ml.data.household import SimulatedTransfer, plan_transfers  # type: ignore[import-not-found]
        from ml.data.simulator import generate_transactions  # type: ignore[import-not-found]

        simulated = generate_transactions(
            persona=self._persona,
            days=self._days,
            start_date=self._start_date,
            seed=self._seed,
        )
        tags = ("demo", self._persona.lower())
        transfers = plan_transfers(simulated, persona=self._persona, seed=self._seed)
        # Stable sort: at the same minute the transfer goes first, as it funds the payment.
        items: list[Any] = [*transfers, *simulated]
        for item in sorted(items, key=lambda i: i.occurred_at):
            if isinstance(item, SimulatedTransfer):
                yield from transfer_legs(item, tags=tags)
                continue
            txn_type = (
                TransactionType.INCOME if item.txn_type == "income" else TransactionType.EXPENSE
            )
            yield RawTransaction(
                occurred_at=item.occurred_at,
                amount_minor=item.amount_minor,
                txn_type=txn_type,
                merchant_raw=item.merchant_raw,
                description=item.description,
                wallet_hint=item.wallet_type,
                category_hint=item.category_hint,
                external_id=item.external_id,
                tags=tags,
            )
