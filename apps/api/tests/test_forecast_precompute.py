"""Precomputed forecasts (ADR-0015).

* No request fits a model: LightGBM ``fit`` and the fitting forecasters' ``forecast`` raise when
  called while an HTTP request is being served (Celery mode: any request; inline mode: any GET).
* Imports and transaction create/update/delete request a (debounced) refresh.
* Cold cache serves the moving-average baseline with ``computing``; changed inputs serve the old
  run with ``stale``; the read never computes.
* Isolation: snapshots and cache keys are per user and per model version.
"""

import time
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import lumen_api.services.factories as factories
from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.forecasting import (
    forecast_input_hash,
    refresh_debounce_key,
    snapshot_cache_key,
    snapshot_to_json,
)
from lumen_api.repositories.analytics_repo import SqlAlchemyAnalyticsRepository
from lumen_api.repositories.forecast_snapshot_repo import SqlAlchemyForecastSnapshotRepository
from lumen_api.repositories.models import CategoryModel, ForecastSnapshotModel, TransactionModel
from lumen_api.services.forecast_cache import InMemoryForecastCache
from lumen_api.services.forecast_refresh import DebouncedTaskRefresher, InlineRefresher

# Importing lumen_api.services.factories put the repository root on sys.path.
import lightgbm  # noqa: E402  isort: skip
from ml.models.forecaster.baselines import SeasonalNaiveForecaster  # noqa: E402  isort: skip
from ml.models.forecaster.interface import DailySpendPoint  # noqa: E402  isort: skip
from ml.models.forecaster.lgbm_model import LightGBMForecaster  # noqa: E402  isort: skip

App = tuple[FastAPI, async_sessionmaker[AsyncSession]]


class FitGuard:
    """Raises (and records) when a model is fitted while a guarded request is in flight."""

    def __init__(self) -> None:
        self.guarded_methods: set[str] = {"GET", "POST", "PATCH", "PUT", "DELETE"}
        self.current: str | None = None
        self.violations: list[tuple[str, str]] = []
        self.calls_outside_requests = 0

    def wrap(self, name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
        guard = self

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if guard.current is not None:
                guard.violations.append((name, guard.current))
                raise AssertionError(f"{name} called while serving {guard.current}")
            guard.calls_outside_requests += 1
            return fn(*args, **kwargs)

        return wrapper

    async def on_request(self, request: Request) -> None:
        if request.method in self.guarded_methods:
            self.current = f"{request.method} {request.url.path}"

    async def on_response(self, response: Response) -> None:
        self.current = None


@pytest.fixture
def fit_guard(monkeypatch: pytest.MonkeyPatch) -> Iterator[FitGuard]:
    guard = FitGuard()
    targets: list[tuple[Any, str]] = [
        (lightgbm.LGBMRegressor, "fit"),
        (LightGBMForecaster, "forecast"),
        (SeasonalNaiveForecaster, "forecast"),
    ]
    for owner, attr in targets:
        monkeypatch.setattr(
            owner, attr, guard.wrap(f"{owner.__name__}.{attr}", getattr(owner, attr))
        )
    yield guard


def _guarded_client(app: FastAPI, guard: FitGuard) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        event_hooks={"request": [guard.on_request], "response": [guard.on_response]},
    )


def _use_settings(app: FastAPI, **update: Any) -> Settings:
    base: Settings = app.dependency_overrides[get_settings]()
    settings = base.model_copy(update=update)
    app.dependency_overrides[get_settings] = lambda: settings
    return settings


async def _register(
    client: AsyncClient, sf: async_sessionmaker[AsyncSession], email: str
) -> tuple[dict[str, str], UUID, str, dict[str, str]]:
    async with sf() as session:
        if not (await session.execute(select(CategoryModel))).scalars().first():
            for name in ("Food & Dining", "Groceries", "Transport", "Shopping", "Others"):
                session.add(CategoryModel(name=name, is_system=True, user_id=None))
            await session.commit()
        cats = {c.name: str(c.id) for c in (await session.execute(select(CategoryModel))).scalars()}
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Fc"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    user_id = UUID(reg.json()["user"]["id"])
    w = await client.post(
        "/api/v1/wallets",
        json={"name": "UPI", "type": "upi", "currency": "INR", "opening_balance_minor": 10_000_000},
        headers=headers,
    )
    assert w.status_code == 201
    return headers, user_id, w.json()["id"], cats


async def _simulate(client: AsyncClient, headers: dict[str, str], wallet: str, days: int) -> None:
    res = await client.post(
        "/api/v1/demo/simulate",
        json={"days": days, "persona": "salaried", "seed": 7, "wallet_id": wallet},
        headers=headers,
    )
    assert res.status_code == 202


async def _run_worker(
    sf: async_sessionmaker[AsyncSession], settings: Settings, user_id: UUID
) -> Any:
    """What the Celery task does, outside any request."""
    async with sf() as session:
        service = factories.build_forecast_precompute_service(session, settings)
        await service.release_refresh_slot(user_id)
        return await service.compute(user_id)


@pytest.mark.asyncio
async def test_no_model_is_fitted_during_any_request(
    test_app: App, fit_guard: FitGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, sf = test_app
    settings = _use_settings(
        app, forecast_refresh_mode="celery", forecast_refresh_debounce_seconds=7.0
    )
    sent: list[tuple[UUID, float]] = []
    monkeypatch.setattr(factories, "_send_precompute_task", lambda u, c: sent.append((u, c)))

    async with _guarded_client(app, fit_guard) as client:
        headers, user_id, wallet, cats = await _register(client, sf, "nofit@example.in")
        await _simulate(client, headers, wallet, 120)  # >= 60 days: the LightGBM path
        # The import batch asked for one refresh, delayed by one debounce window.
        assert sent == [(user_id, 7.0)]

        created = await client.post(
            "/api/v1/transactions",
            json={
                "wallet_id": wallet,
                "amount_minor": 45_000,
                "type": "expense",
                "category_id": cats["Groceries"],
                "merchant_raw": "DMart",
            },
            headers=headers,
        )
        assert created.status_code == 201
        assert len(sent) == 1  # absorbed by the debounce window

        # Cold: nothing stored yet -> moving-average baseline, flagged, refresh already queued.
        fc = (await client.get("/api/v1/ml/forecast?horizon=30", headers=headers)).json()
        assert fc["status"] == "computing"
        assert fc["model_name"] == "moving_average_28d"
        assert fc["low_data_confidence"] is True
        assert fc["data_sufficiency"] == "sufficient"
        assert fc["refresh_queued"] is True
        assert len(fc["daily"]) == 30
        budget = await client.post(
            "/api/v1/budgets",
            json={
                "category_id": cats["Groceries"],
                "month": date.today().strftime("%Y-%m"),
                "amount_minor": 900_000,
            },
            headers=headers,
        )
        assert budget.status_code == 201
        risk = (await client.get("/api/v1/ml/budget-risk", headers=headers)).json()
        assert risk["status"] == "computing"
        assert risk["items"] and risk["items"][0]["low_data_confidence"] is True
        assert len(sent) == 1

    # The worker fits (outside any request).
    outcome = await _run_worker(sf, settings, user_id)
    assert outcome.skipped is False
    assert fit_guard.calls_outside_requests > 0

    async with _guarded_client(app, fit_guard) as client:
        fc2 = (await client.get("/api/v1/ml/forecast?horizon=30", headers=headers)).json()
        assert fc2["status"] == "ready"
        assert fc2["model_name"] == "lightgbm_quantile"
        assert fc2["cached"] is True  # the task wrote the cache
        assert fc2["input_hash"] == outcome.input_hash
        risk2 = (await client.get("/api/v1/ml/budget-risk", headers=headers)).json()
        assert risk2["status"] == "ready"

        # Update and delete each request a refresh once the previous run has started.
        txn_id = created.json()["id"]
        sent.clear()
        patched = await client.patch(
            f"/api/v1/transactions/{txn_id}", json={"amount_minor": 55_000}, headers=headers
        )
        assert patched.status_code == 200
        assert sent == [(user_id, 7.0)]
        stale = (await client.get("/api/v1/ml/forecast?horizon=30", headers=headers)).json()
        assert stale["status"] == "stale"
        assert stale["input_hash"] == outcome.input_hash  # the old run, labelled as such
        await factories._get_forecast_cache(settings).delete(refresh_debounce_key(user_id))
        deleted = await client.delete(f"/api/v1/transactions/{txn_id}", headers=headers)
        assert deleted.status_code == 204
        assert len(sent) == 2

    assert fit_guard.violations == []


@pytest.mark.asyncio
async def test_inline_mode_computes_after_writes_and_never_on_read(
    test_app: App, fit_guard: FitGuard
) -> None:
    app, sf = test_app
    fit_guard.guarded_methods = {"GET"}  # inline fallback: writes may compute, reads never
    async with _guarded_client(app, fit_guard) as client:
        headers, user_id, wallet, _ = await _register(client, sf, "inline@example.in")
        await _simulate(client, headers, wallet, 90)
        ready = (await client.get("/api/v1/ml/forecast", headers=headers)).json()
        assert ready["status"] == "ready"
        assert ready["model_name"] == "lightgbm_quantile"

        # Inputs changed behind the service's back (SQL, no domain event): the read hashes the
        # current history, labels the old run stale and, inline, queues nothing.
        async with sf() as session:
            txn = (
                await session.execute(
                    select(TransactionModel)
                    .where(TransactionModel.user_id == user_id, TransactionModel.type == "expense")
                    .limit(1)
                )
            ).scalar_one()
            txn.amount_minor += 1_00
            await session.commit()
        stale = (await client.get("/api/v1/ml/forecast", headers=headers)).json()
        assert stale["status"] == "stale"
        assert stale["input_hash"] == ready["input_hash"]
        assert stale["computed_at"] == ready["computed_at"]
        assert stale["refresh_queued"] is False
        assert (await client.get("/api/v1/ml/budget-risk", headers=headers)).status_code == 200

        # Nothing stored: baseline, still no fit on the read.
        async with sf() as session:
            await session.execute(
                ForecastSnapshotModel.__table__.delete().where(
                    ForecastSnapshotModel.user_id == user_id
                )
            )
            await session.commit()
        cold = (await client.get("/api/v1/ml/forecast", headers=headers)).json()
        assert cold["status"] == "computing"
        assert cold["model_name"] == "moving_average_28d"
    assert fit_guard.violations == []


@pytest.mark.asyncio
async def test_snapshots_and_cache_keys_are_per_user_and_model_version(
    test_app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, sf = test_app
    settings = _use_settings(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers_a, user_a, wallet_a, _ = await _register(client, sf, "fc_a@example.in")
        headers_b, user_b, _, _ = await _register(client, sf, "fc_b@example.in")
        await _simulate(client, headers_a, wallet_a, 45)
        fc_a = (await client.get("/api/v1/ml/forecast", headers=headers_a)).json()
        assert fc_a["status"] == "ready" and fc_a["total_p50_minor"] > 0

        async with sf() as session:
            repo = SqlAlchemyForecastSnapshotRepository(session)
            snap_a = await repo.get(user_a)
            assert snap_a is not None and snap_a.user_id == user_a
            assert await repo.get(user_b) is None

        # Keys carry the user id and the model version.
        version = factories.forecast_model_version()
        key_a = snapshot_cache_key(user_a, version, snap_a.input_hash)
        assert str(user_a) in key_a and version in key_a

        # Plant A's snapshot under the key B's current (empty) inputs resolve to: never served.
        hash_b = forecast_input_hash([], {}, model_version=version)
        cache = factories._get_forecast_cache(settings)
        await cache.set_json(
            snapshot_cache_key(user_b, version, hash_b), snapshot_to_json(snap_a), 3600
        )
        fc_b = (await client.get("/api/v1/ml/forecast", headers=headers_b)).json()
        assert fc_b["total_p50_minor"] == 0
        assert fc_b["by_category"] == []
        assert fc_b["input_hash"] == hash_b != fc_a["input_hash"]
        assert fc_b["data_sufficiency"] == "none"

        # A snapshot from another model version is not served: baseline until recomputed.
        async with sf() as session:
            await session.execute(
                update(ForecastSnapshotModel)
                .where(ForecastSnapshotModel.user_id == user_a)
                .values(model_version="lightgbm_quantile-p0-old")
            )
            await session.commit()
        await cache.invalidate_prefix(f"ml:forecast:{user_a}:")
        other_version = (await client.get("/api/v1/ml/forecast", headers=headers_a)).json()
        assert other_version["status"] == "computing"
        assert other_version["model_name"] == "moving_average_28d"

        # B's writes never touch A's stored run.
        async with sf() as session:
            before = await session.get(ForecastSnapshotModel, user_a)
            assert before is not None
            before_hash = before.input_hash
        await _simulate(
            client,
            headers_b,
            (await client.get("/api/v1/wallets", headers=headers_b)).json()[0]["id"],
            10,
        )
        async with sf() as session:
            after = await session.get(ForecastSnapshotModel, user_a)
            assert after is not None and after.input_hash == before_hash
            assert await session.get(ForecastSnapshotModel, user_b) is not None


@pytest.mark.asyncio
async def test_precompute_skips_unchanged_inputs(test_app: App) -> None:
    app, sf = test_app
    settings = _use_settings(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers, user_id, wallet, _ = await _register(client, sf, "skip@example.in")
        await _simulate(client, headers, wallet, 20)
    again = await _run_worker(sf, settings, user_id)
    assert again.skipped is True
    async with sf() as session:
        forced = await factories.build_forecast_precompute_service(session, settings).compute(
            user_id, force=True
        )
    assert forced.skipped is False and forced.input_hash == again.input_hash


@pytest.mark.asyncio
async def test_debounce_coalesces_refreshes_per_user() -> None:
    cache = InMemoryForecastCache()
    sent: list[UUID] = []
    refresher = DebouncedTaskRefresher(
        cache=cache, send=lambda u, _c: sent.append(u), window_seconds=5
    )
    a, b = UUID(int=1), UUID(int=2)
    for _ in range(3):
        assert await refresher.request_refresh(a, from_read=False) is True
    assert await refresher.request_refresh(b, from_read=True) is True
    assert sent == [a, b]
    await cache.delete(refresh_debounce_key(a))  # the task started
    await refresher.request_refresh(a, from_read=False)
    assert sent == [a, b, a]

    def broken(_u: UUID, _c: float) -> None:
        raise ConnectionError("broker down")

    failing = DebouncedTaskRefresher(cache=cache, send=broken, window_seconds=5)
    c = UUID(int=3)
    assert await failing.request_refresh(c, from_read=False) is False
    # The slot stays held: an outage costs one attempt per window, not one per write.
    assert await cache.add(refresh_debounce_key(c), 10) is False

    # A broker that hangs does not hold the request (nor the event loop) beyond the timeout.
    hanging = DebouncedTaskRefresher(
        cache=cache,
        send=lambda _u, _c: time.sleep(1.5),
        window_seconds=5,
        send_timeout_seconds=0.1,
    )
    started = time.perf_counter()
    assert await hanging.request_refresh(UUID(int=4), from_read=False) is False
    assert time.perf_counter() - started < 1.0

    computed: list[UUID] = []

    async def compute(u: UUID) -> None:
        computed.append(u)

    inline = InlineRefresher(compute)
    assert await inline.request_refresh(a, from_read=True) is False
    assert await inline.request_refresh(a, from_read=False) is True
    assert computed == [a]


def _series(days: int) -> list[DailySpendPoint]:
    start = date(2026, 1, 1)
    return [
        DailySpendPoint(
            day=start + timedelta(days=i), amount_minor=40_000 + (i % 7) * 9_000 + (i * 37) % 11_000
        )
        for i in range(days)
    ]


@pytest.mark.parametrize("days", [30, 120])
def test_stored_horizon_slice_equals_a_direct_forecast(days: int) -> None:
    """Serving horizon h as the first h days of the stored 90-day run changes nothing."""
    fc = LightGBMForecaster()
    series = _series(days)
    long = fc.forecast(series, 90)
    for h in (1, 15, 31):
        short = fc.forecast(series, h)
        assert long.points[:h] == short.points
        assert sum(p.p50_minor for p in long.points[:h]) == short.total_p50_minor


@pytest.mark.asyncio
async def test_expense_series_uses_split_categories_and_is_user_scoped(test_app: App) -> None:
    app, sf = test_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers, user_id, wallet, cats = await _register(client, sf, "split_a@example.in")
        other_headers, _, other_wallet, _ = await _register(client, sf, "split_b@example.in")
        food, shopping = cats["Food & Dining"], cats["Shopping"]
        day = "2026-11-03T08:00:00Z"
        bodies: list[tuple[dict[str, str], dict[str, Any]]] = [
            (headers, {"wallet_id": wallet, "amount_minor": 10_000, "category_id": food}),
            (
                headers,
                {
                    "wallet_id": wallet,
                    "amount_minor": 50_000,
                    "splits": [
                        {"category_id": food, "amount_minor": 20_000},
                        {"category_id": shopping, "amount_minor": 30_000},
                    ],
                },
            ),
            (other_headers, {"wallet_id": other_wallet, "amount_minor": 7, "category_id": food}),
        ]
        for hdrs, body in bodies:
            res = await client.post(
                "/api/v1/transactions",
                json={**body, "type": "expense", "merchant_raw": "X", "occurred_at": day},
                headers=hdrs,
            )
            assert res.status_code == 201, res.text
    async with sf() as session:
        total, by_category = await SqlAlchemyAnalyticsRepository(session).get_daily_expense_series(
            user_id
        )
    nov3 = date(2026, 11, 3)
    assert total == [(nov3, 60_000)]
    assert by_category == {UUID(food): [(nov3, 30_000)], UUID(shopping): [(nov3, 30_000)]}
