"""Held-out dataset replay: instant N-day replay, paced live stream, hidden labels, isolation."""

from __future__ import annotations

import gzip
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.entities import TransactionType, User
from lumen_api.ingestion.replay_source import ReplaySource
from lumen_api.repositories.models import ReplayLabelModel, TransactionModel
from lumen_api.repositories.replay_repo import SqlAlchemyReplayRepository
from lumen_api.repositories.user_repo import SqlAlchemyUserRepository
from lumen_api.services.factories import build_demo_service, build_ingestion_service
from lumen_api.services.replay_service import ReplayService, ReplayTickResult

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo-password-for-tests-only"

#: Labels the salaried simulator persona produces, two merchants each (one recurring).
_LABELS = (
    "Food & Dining",
    "Groceries",
    "Transport",
    "Shopping",
    "Health",
    "Entertainment",
    "Bills & Utilities",
    "Income",
    "Rent",
)


def _write_pool(path: Path) -> Path:
    rows: list[dict[str, str]] = []
    for i, label in enumerate(_LABELS):
        for j in range(3):  # recurring merchant
            rows.append(
                {
                    "row_key": f"r{i:02d}m{j}",
                    "split": "merchant_heldout",
                    "source_dataset": "synthetic_test",
                    "description": f"UPI/{1000 + j}/RECURRING MERCHANT {i}/okaxis",
                    "merchant_norm": f"recurring merchant {i}",
                    "true_label": label,
                }
            )
        rows.append(
            {
                "row_key": f"r{i:02d}s",
                "split": "final_test",
                "source_dataset": "synthetic_test",
                "description": f"POS ONE OFF SHOP {i}",
                "merchant_norm": f"one off shop {i}",
                "true_label": label,
            }
        )
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    return path


@pytest.fixture
def pool_path(tmp_path: Path) -> Path:
    return _write_pool(tmp_path / "pool.jsonl.gz")


def _settings(pool: Path, **overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "jwt_secret_key": "test-secret-key-for-lumen-pytest-only-32chars",
        "auth_rate_limit_requests": 50,
        "auth_rate_limit_window_seconds": 60,
        "demo_mode_enabled": True,
        "demo_user_email": DEMO_EMAIL,
        "demo_user_password": SecretStr(DEMO_PASSWORD),
        "registration_enabled": True,
        "replay_pool_path": str(pool),
    }
    base.update(overrides)
    return Settings(**base)


async def _seed_and_login(
    app: FastAPI,
    factory: async_sessionmaker[AsyncSession],
    client: AsyncClient,
    settings: Settings,
) -> dict[str, str]:
    app.dependency_overrides[get_settings] = lambda: settings
    async with factory() as session:
        await build_demo_service(session, settings).seed()
    res = await client.post("/api/v1/auth/demo")
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def _register(client: AsyncClient, email: str) -> dict[str, str]:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Person"},
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_replay_source_never_passes_the_true_label(pool_path: Path) -> None:
    source = ReplaySource(days=30, start_date=date(2026, 1, 1), seed=3, pool_path=pool_path)
    raws = list(source.fetch())
    assert raws, "replay produced no rows"
    assert all(r.category_hint is None for r in raws)
    assert all(r.tags == ("demo", "replay") for r in raws)
    # Every dataset row has a label; the household's own transfers are not dataset rows.
    replayed = [r for r in raws if r.txn_type != TransactionType.TRANSFER]
    assert {r.external_id for r in replayed} == set(source.labels)
    assert len(replayed) < len(raws)
    assert all(r.transfer_ref and r.direction for r in raws if r not in replayed)
    assert {lbl.split for lbl in source.labels.values()} <= {"final_test", "merchant_heldout"}
    # Deterministic for a seed.
    again = list(
        ReplaySource(days=30, start_date=date(2026, 1, 1), seed=3, pool_path=pool_path).fetch()
    )
    assert [r.external_id for r in again] == [r.external_id for r in raws]


async def test_replay_days_stores_rows_and_hidden_labels(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    pool_path: Path,
) -> None:
    app, factory = test_app
    headers = await _seed_and_login(app, factory, client, _settings(pool_path))

    res = await client.post(
        "/api/v1/demo/replay",
        json={"days": 30, "start_date": "2026-01-01", "seed": 5},
        headers=headers,
    )
    assert res.status_code == 202, res.text
    body = res.json()
    assert body["imported_rows"] > 0
    assert 0 < body["labels_stored"] < body["imported_rows"]
    assert "held-out" in body["provenance"]

    # Replaying the same window again imports nothing and stores no duplicate labels.
    again = await client.post(
        "/api/v1/demo/replay",
        json={"days": 30, "start_date": "2026-01-01", "seed": 5},
        headers=headers,
    )
    assert again.json()["imported_rows"] == 0
    assert again.json()["labels_stored"] == 0

    async with factory() as session:
        labels = (
            await session.execute(select(func.count()).select_from(ReplayLabelModel))
        ).scalar_one()
        txns = (
            await session.execute(select(func.count()).select_from(TransactionModel))
        ).scalar_one()
        transfer_legs = (
            await session.execute(
                select(func.count())
                .select_from(TransactionModel)
                .where(TransactionModel.type == "transfer")
            )
        ).scalar_one()
    assert txns == body["imported_rows"]
    assert labels == body["labels_stored"] == txns - transfer_legs

    # The label is not part of any product response.
    listing = await client.get("/api/v1/transactions?limit=100", headers=headers)
    assert listing.status_code == 200
    assert "true_label" not in listing.text
    assert "synthetic_test" not in listing.text

    acc = (await client.get("/api/v1/demo/replay/accuracy", headers=headers)).json()
    assert acc["labelled_rows"] == body["labels_stored"]
    assert acc["scored_rows"] == body["labels_stored"]  # inline processing predicted every row
    for band in acc["bands"]:
        assert 0 <= band["correct"] <= band["rows"]


async def test_replay_is_demo_only_and_labels_are_user_scoped(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    pool_path: Path,
) -> None:
    app, factory = test_app
    demo_headers = await _seed_and_login(app, factory, client, _settings(pool_path))
    other = await _register(client, "other@example.com")

    for method, url, payload in (
        ("post", "/api/v1/demo/replay", {"days": 5}),
        ("post", "/api/v1/demo/replay/live/start", {}),
        ("post", "/api/v1/demo/replay/live/tick", None),
        ("post", "/api/v1/demo/replay/live/stop", None),
        ("get", "/api/v1/demo/replay/live", None),
    ):
        kwargs: dict[str, Any] = {"headers": other}
        if payload is not None:
            kwargs["json"] = payload
        res = await getattr(client, method)(url, **kwargs)
        assert res.status_code == 403, (url, res.text)
        assert res.json()["error"]["code"] == "REPLAY_DEMO_ONLY"

    done = await client.post(
        "/api/v1/demo/replay", json={"days": 20, "start_date": "2026-02-01"}, headers=demo_headers
    )
    assert done.json()["labels_stored"] > 0

    # User B sees none of the demo user's labels or accuracy.
    acc_b = (await client.get("/api/v1/demo/replay/accuracy", headers=other)).json()
    assert acc_b == {"labelled_rows": 0, "scored_rows": 0, "bands": []}
    async with factory() as session:
        b = await SqlAlchemyUserRepository(session).get_by_email("other@example.com")
        assert b is not None
        repo = SqlAlchemyReplayRepository(session)
        assert await repo.count_labels(b.id) == 0
        assert await repo.accuracy_by_version_and_band(b.id) == []


async def test_replay_disabled_when_demo_mode_off(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    pool_path: Path,
) -> None:
    app, factory = test_app
    settings = _settings(pool_path)
    headers = await _seed_and_login(app, factory, client, settings)
    app.dependency_overrides[get_settings] = lambda: _settings(pool_path, demo_mode_enabled=False)
    res = await client.post("/api/v1/demo/replay", json={"days": 5}, headers=headers)
    assert res.status_code == 403


async def test_missing_pool_is_a_clear_404(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    app, factory = test_app
    headers = await _seed_and_login(app, factory, client, _settings(tmp_path / "absent.jsonl.gz"))
    res = await client.post("/api/v1/demo/replay", json={"days": 5}, headers=headers)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "REPLAY_POOL_MISSING"
    assert "python -m ml.data.replay build" in res.json()["error"]["message"]


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _stream_rows(tick: ReplayTickResult) -> int:
    """Stream positions a tick covered: a labelled row is one, a transfer's two legs are one."""
    transfer_legs = tick.ingested - tick.labels_stored
    assert transfer_legs % 2 == 0
    return tick.labels_stored + transfer_legs // 2


async def test_live_stream_ingests_rows_as_they_fall_due(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    pool_path: Path,
) -> None:
    app, factory = test_app
    settings = _settings(pool_path, replay_max_rows_per_tick=50)
    await _seed_and_login(app, factory, client, settings)
    clock = _Clock(datetime(2026, 3, 1, 9, 0, tzinfo=UTC))

    async with factory() as session:
        user: User | None = await SqlAlchemyUserRepository(session).get_by_email(DEMO_EMAIL)
        assert user is not None
        svc = ReplayService(
            settings=settings,
            ingestion_service=build_ingestion_service(session, settings),
            replay_repo=SqlAlchemyReplayRepository(session),
            clock=clock,
        )
        stream = await svc.start_stream(user, rows_per_minute=6, seed=11)  # one row per 10 s
        assert stream.cursor == 0 and stream.active and stream.total_rows > 60

        first = await svc.tick(user)  # row 0 is due at start
        assert _stream_rows(first) == 1
        assert (await svc.tick(user)).ingested == 0  # nothing new is due yet

        clock.now += timedelta(seconds=35)  # rows 1..3 fall due
        second = await svc.tick(user)
        assert _stream_rows(second) == 3 and second.stream is not None and second.stream.cursor == 4

        clock.now += timedelta(hours=1)  # 360 rows due, capped at 50 per tick
        third = await svc.tick(user)
        assert _stream_rows(third) == 50 and third.stream is not None and third.stream.cursor == 54

        rows = (
            (
                await session.execute(
                    select(TransactionModel.occurred_at).order_by(TransactionModel.occurred_at)
                )
            )
            .scalars()
            .all()
        )
        stamps = sorted({r if r.tzinfo else r.replace(tzinfo=UTC) for r in rows})
        # Stamped with their due times: start + i * 10 s.
        assert stamps[0] == datetime(2026, 3, 1, 9, 0, tzinfo=UTC)
        assert stamps[3] == datetime(2026, 3, 1, 9, 0, 30, tzinfo=UTC)

        stopped = await svc.stop_stream(user)
        assert stopped is not None and not stopped.active
        clock.now += timedelta(hours=1)
        assert (await svc.tick(user)).ingested == 0


async def test_live_stream_endpoints(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    pool_path: Path,
) -> None:
    app, factory = test_app
    headers = await _seed_and_login(app, factory, client, _settings(pool_path))
    assert (await client.get("/api/v1/demo/replay/live", headers=headers)).json() is None
    started = await client.post(
        "/api/v1/demo/replay/live/start", json={"rows_per_minute": 30, "seed": 2}, headers=headers
    )
    assert started.status_code == 200, started.text
    assert started.json()["active"] is True
    tick = await client.post("/api/v1/demo/replay/live/tick", headers=headers)
    assert tick.status_code == 200
    assert tick.json()["stream"]["cursor"] == 1
    # One dataset row with its label, or the two legs of one transfer.
    assert (tick.json()["ingested"], tick.json()["labels_stored"]) in {(1, 1), (2, 0)}
    stopped = await client.post("/api/v1/demo/replay/live/stop", headers=headers)
    assert stopped.json()["active"] is False
