"""Held-out dataset replay for the demo account (instant N-day replay and a paced live stream).

The replayed rows are real held-out dataset text on a simulated timeline (see
``ml/data/replay.py``). Their true labels are written to ``replay_labels`` and are read back only
to score the categoriser online; categorisation, review and analytics never see them.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from lumen_api.core.config import Settings
from lumen_api.domain.entities import (
    ReplayAccuracyRow,
    ReplayLabelWrite,
    ReplayStream,
    User,
)
from lumen_api.domain.errors import AuthorizationError, NotFoundError
from lumen_api.domain.repositories import ReplayRepository
from lumen_api.ingestion.replay_source import ReplaySource
from lumen_api.services.demo_wallets import DEFAULT_PERSONA
from lumen_api.services.ingestion_service import IngestionResult, IngestionService

#: A live stream replays a 90-day simulated sequence, re-timed to its due times.
STREAM_DAYS = 90


@dataclass(frozen=True, slots=True)
class ReplayRunResult:
    ingestion: IngestionResult | None
    labels_stored: int


@dataclass(frozen=True, slots=True)
class ReplayTickResult:
    stream: ReplayStream | None
    ingested: int
    labels_stored: int
    batch_id: str | None


@dataclass(frozen=True, slots=True)
class OnlineAccuracy:
    labelled_rows: int
    rows: list[ReplayAccuracyRow]


class ReplayService:
    def __init__(
        self,
        *,
        settings: Settings,
        ingestion_service: IngestionService,
        replay_repo: ReplayRepository,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._ingestion = ingestion_service
        self._repo = replay_repo
        self._clock = clock or (lambda: datetime.now(UTC))
        self._pool_path = Path(settings.replay_pool_path) if settings.replay_pool_path else None

    def _require_demo(self, user: User) -> None:
        if not (self._settings.demo_mode_enabled and user.is_demo):
            raise AuthorizationError(
                code="REPLAY_DEMO_ONLY",
                message="Dataset replay runs only for the demo account.",
            )

    async def _ingest(
        self, user: User, source: ReplaySource, filename: str
    ) -> tuple[IngestionResult, int]:
        try:
            result = await self._ingestion.ingest(user_id=user.id, source=source, filename=filename)
        except FileNotFoundError as exc:
            raise NotFoundError(code="REPLAY_POOL_MISSING", message=str(exc)) from exc
        labels = [
            ReplayLabelWrite(
                transaction_id=txn.id,
                row_key=lbl.row_key,
                split=lbl.split,
                source_dataset=lbl.source_dataset,
                true_label=lbl.true_label,
            )
            for txn, ext_id in zip(result.transactions, result.created_external_ids, strict=True)
            if ext_id is not None and (lbl := source.labels.get(ext_id)) is not None
        ]
        stored = await self._repo.add_labels(user_id=user.id, labels=labels)
        return result, stored

    async def replay_days(
        self,
        user: User,
        *,
        days: int,
        start_date: date | None = None,
        seed: int = 42,
        persona: str = DEFAULT_PERSONA,
    ) -> ReplayRunResult:
        """Replay ``days`` of held-out rows at once (stored now, categorised by the batch job)."""
        self._require_demo(user)
        start = start_date or (self._clock().date() - timedelta(days=days))
        source = ReplaySource(
            days=days, start_date=start, seed=seed, persona=persona, pool_path=self._pool_path
        )
        result, stored = await self._ingest(
            user, source, f"replay-heldout-{persona}-{days}d-{start.isoformat()}-seed{seed}"
        )
        return ReplayRunResult(ingestion=result, labels_stored=stored)

    async def get_stream(self, user: User) -> ReplayStream | None:
        self._require_demo(user)
        return await self._repo.get_stream(user.id)

    async def start_stream(self, user: User, *, rows_per_minute: int, seed: int) -> ReplayStream:
        """(Re)start a paced stream: row ``i`` becomes due ``i * 60 / rows_per_minute`` seconds
        after now and is stamped with that time."""
        self._require_demo(user)
        now = self._clock()
        try:
            total = len(
                ReplaySource(
                    days=STREAM_DAYS, start_date=now.date(), seed=seed, pool_path=self._pool_path
                ).generate()
            )
        except FileNotFoundError as exc:
            raise NotFoundError(code="REPLAY_POOL_MISSING", message=str(exc)) from exc
        return await self._repo.save_stream(
            ReplayStream(
                user_id=user.id,
                seed=seed,
                rows_per_minute=rows_per_minute,
                total_rows=total,
                cursor=0,
                active=True,
                started_at=now,
                updated_at=now,
            )
        )

    async def stop_stream(self, user: User) -> ReplayStream | None:
        self._require_demo(user)
        stream = await self._repo.get_stream(user.id)
        if stream is None or not stream.active:
            return stream
        stream.active = False
        return await self._repo.save_stream(stream)

    async def tick(self, user: User) -> ReplayTickResult:
        """Ingest every row that has fallen due since the last tick (at most
        ``replay_max_rows_per_tick``). Idempotent and safe to call from any poller."""
        self._require_demo(user)
        stream = await self._repo.get_stream(user.id)
        if stream is None or not stream.active:
            return ReplayTickResult(stream=stream, ingested=0, labels_stored=0, batch_id=None)
        spacing = timedelta(seconds=60 / stream.rows_per_minute)
        started = stream.started_at
        if started.tzinfo is None:  # SQLite returns naive datetimes
            started = started.replace(tzinfo=UTC)
        elapsed = (self._clock() - started).total_seconds()
        due = min(stream.total_rows, math.floor(elapsed / spacing.total_seconds()) + 1)
        new_cursor = min(due, stream.cursor + self._settings.replay_max_rows_per_tick)
        if new_cursor <= stream.cursor:
            return ReplayTickResult(stream=stream, ingested=0, labels_stored=0, batch_id=None)
        old_cursor = stream.cursor
        finished = new_cursor >= stream.total_rows
        # Claim the rows first (compare-and-set), so concurrent ticks never ingest them twice.
        if not await self._repo.advance_stream(
            user_id=user.id, expected_cursor=old_cursor, new_cursor=new_cursor, active=not finished
        ):
            current = await self._repo.get_stream(user.id)
            return ReplayTickResult(stream=current, ingested=0, labels_stored=0, batch_id=None)
        source = ReplaySource(
            days=STREAM_DAYS,
            start_date=started.date(),
            seed=stream.seed,
            pool_path=self._pool_path,
            window=(old_cursor, new_cursor),
            retime_from=started,
            spacing=spacing,
        )
        try:
            result, stored = await self._ingest(
                user, source, f"replay-live-seed{stream.seed}-{old_cursor}-{new_cursor}"
            )
        except Exception:
            # Release the claim so the next tick retries these rows.
            await self._repo.advance_stream(
                user_id=user.id, expected_cursor=new_cursor, new_cursor=old_cursor, active=True
            )
            raise
        return ReplayTickResult(
            stream=await self._repo.get_stream(user.id),
            ingested=result.imported_rows,
            labels_stored=stored,
            batch_id=str(result.batch.id),
        )

    async def online_accuracy(self, user: User) -> OnlineAccuracy:
        """First-prediction accuracy on this user's replayed rows, per model version and band."""
        return OnlineAccuracy(
            labelled_rows=await self._repo.count_labels(user.id),
            rows=await self._repo.accuracy_by_version_and_band(user.id),
        )
