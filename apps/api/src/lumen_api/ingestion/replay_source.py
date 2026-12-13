"""Held-out dataset replay as a TransactionSource (wraps ml/data/replay.py).

Rows carry real held-out text (final_test / merchant_heldout, filtered against train and val) on
a simulator timeline. The true label is NOT passed to ingestion: ``category_hint`` stays empty and
the label is exposed separately through :attr:`ReplaySource.labels`, keyed by ``external_id``, for
the caller to store in the evaluation table. The household's own transfers (ml/data/household.py)
run alongside the replayed rows; they are not dataset rows, so they carry no label.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from lumen_api.domain.entities import TransactionSource as TransactionSourceKind
from lumen_api.domain.entities import TransactionType
from lumen_api.ingestion.base import RawTransaction
from lumen_api.ingestion.household import transfer_legs

REPLAY_TAGS = ("demo", "replay")


def _ensure_repo_root_on_path() -> None:
    for parent in Path(__file__).resolve().parents:
        if (parent / "ml" / "data" / "replay.py").is_file():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            return


def _replay_module() -> Any:
    _ensure_repo_root_on_path()
    import ml.data.replay as replay  # type: ignore[import-not-found]

    return replay


def _household_module() -> Any:
    _ensure_repo_root_on_path()
    import ml.data.household as household  # type: ignore[import-not-found]

    return household


@lru_cache(maxsize=4)
def _cached_pool(path: str, mtime_ns: int) -> tuple[Any, ...]:
    del mtime_ns  # part of the cache key only: a rebuilt pool is reloaded
    return tuple(_replay_module().load_pool(Path(path)))


def default_pool_path() -> Path:
    path: Path = _replay_module().POOL_PATH
    return path


def load_pool(path: Path | None = None) -> tuple[Any, ...]:
    p = path or default_pool_path()
    if not p.is_file():
        raise FileNotFoundError(
            f"Replay pool not found at {p}. Build it with: python -m ml.data.replay build"
        )
    return _cached_pool(str(p), p.stat().st_mtime_ns)


@dataclass(frozen=True, slots=True)
class ReplayLabel:
    row_key: str
    split: str
    source_dataset: str
    true_label: str


class ReplaySource:
    """Replay ``days`` of held-out rows; optionally a slice re-timed for a paced live stream.

    ``window`` selects rows ``[start, stop)`` of the generated sequence. With ``retime_from`` set,
    row ``i`` is stamped ``retime_from + i * spacing`` (its due time in a live stream) instead of
    its simulated timestamp. A transfer is one row of the sequence and yields both its legs, so a
    window never splits a pair.
    """

    source_type = TransactionSourceKind.SIMULATOR

    def __init__(
        self,
        *,
        days: int,
        start_date: date | None = None,
        seed: int = 42,
        persona: str = "balanced",
        pool_path: Path | None = None,
        window: tuple[int, int] | None = None,
        retime_from: datetime | None = None,
        spacing: timedelta | None = None,
    ) -> None:
        self._days = days
        self._start_date = start_date
        self._seed = seed
        self._persona = persona
        self._pool_path = pool_path
        self._window = window
        self._retime_from = retime_from
        self._spacing = spacing or timedelta(0)
        self.labels: dict[str, ReplayLabel] = {}

    def generate(self) -> list[Any]:
        txns, _skipped = _replay_module().generate_replay(
            load_pool(self._pool_path),
            days=self._days,
            start_date=self._start_date,
            seed=self._seed,
            persona=self._persona,
        )
        transfers = _household_module().plan_transfers(txns, persona=self._persona, seed=self._seed)
        # Stable sort: at the same minute the transfer goes first, as it funds the payment.
        return sorted([*transfers, *txns], key=lambda t: t.occurred_at)

    def fetch(self) -> Iterable[RawTransaction]:
        txns = self.generate()
        start, stop = self._window or (0, len(txns))
        transfer_type = _household_module().SimulatedTransfer
        out: list[RawTransaction] = []
        for idx in range(start, min(stop, len(txns))):
            item = txns[idx]
            occurred_at = (
                self._retime_from + idx * self._spacing
                if self._retime_from is not None
                else item.occurred_at
            )
            if isinstance(item, transfer_type):
                out.extend(transfer_legs(item, tags=REPLAY_TAGS, occurred_at=occurred_at))
                continue
            self.labels[item.external_id] = ReplayLabel(
                row_key=item.row_key,
                split=item.split,
                source_dataset=item.source_dataset,
                true_label=item.true_label,
            )
            out.append(
                RawTransaction(
                    occurred_at=occurred_at,
                    amount_minor=item.amount_minor,
                    txn_type=(
                        TransactionType.INCOME
                        if item.txn_type == "income"
                        else TransactionType.EXPENSE
                    ),
                    merchant_raw=item.description,
                    description=item.description,
                    wallet_hint=item.wallet_type,
                    category_hint=None,  # the true label never enters the product path
                    external_id=item.external_id,
                    tags=REPLAY_TAGS,
                )
            )
        return out
