"""The audit log: what is recorded, what never is, who may read it, and that it only grows."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError

from lumen_api.core.config import Settings
from lumen_api.domain.audit import AuditAction, AuditActor
from lumen_api.repositories.audit_repo import SqlAlchemyAuditRepository
from lumen_api.repositories.models import AuditLogModel, UserModel
from lumen_api.services import factories
from lumen_api.services.audit_service import AuditTrail
from lumen_api.services.factories import build_audit_trail, build_demo_service
from tests.test_demo_mode import _demo_settings
from tests.test_ml_pipeline import _register_and_create_wallet, _seed_categories_and_get_map
from tests.test_model_health_api import (
    TOKEN,
    Factory,
    _demo,
    _fresh_model_cache,  # noqa: F401  (autouse fixture)
    _make_demo,
    _refresh,
    _spend,
    exported,  # noqa: F401
)

URL = "/api/v1/admin/audit"


async def _entries(
    client: AsyncClient, headers: dict[str, str] = TOKEN, **params: Any
) -> list[dict[str, Any]]:
    res = await client.get(URL, headers=headers, params=params)
    assert res.status_code == 200, res.text
    entries: list[dict[str, Any]] = res.json()["entries"]
    return entries


async def _wallet(client: AsyncClient, headers: dict[str, str], name: str) -> str:
    body = {"name": name, "type": "bank", "opening_balance_minor": 987_654}
    res = await client.post("/api/v1/wallets", json=body, headers=headers)
    assert res.status_code == 201, res.text
    return str(res.json()["id"])


async def test_wallet_changes_are_recorded_with_their_request_id(
    client: AsyncClient,
    test_app: tuple[FastAPI, Factory],
    exported: Settings,  # noqa: F811
) -> None:
    headers, first, user_id = await _demo(client, test_app[1], "demo@example.in")
    second = await _wallet(client, headers, "Travel fund")
    moved = await client.post(
        f"/api/v1/wallets/{second}/transfer",
        json={"to_wallet_id": first, "amount_minor": 123_456},
        headers={**headers, "X-Request-ID": "caller-request-1"},
    )
    assert moved.status_code in (200, 201), moved.text
    assert moved.headers["X-Request-ID"] == "caller-request-1"
    for archived in (True, True, False):  # the repeat changes nothing, so it is not recorded
        res = await client.patch(
            f"/api/v1/wallets/{second}", json={"is_archived": archived}, headers=headers
        )
        assert res.status_code == 200, res.text
    # A refused action is not recorded either.
    refused = await client.post(
        f"/api/v1/wallets/{first}/transfer",
        json={"to_wallet_id": first, "amount_minor": 1},
        headers=headers,
    )
    assert refused.status_code == 422

    entries = await _entries(client, headers)
    assert [e["action"] for e in entries] == [
        "wallet.restored",
        "wallet.archived",
        "wallet.transferred",
        "wallet.created",
        "wallet.created",
    ]
    assert {e["user_id"] for e in entries} == {str(user_id)}
    assert {e["actor"] for e in entries} == {"user"}
    transfer = entries[2]
    assert transfer["request_id"] == "caller-request-1"
    assert transfer["target_type"] == "transfer"
    assert transfer["metadata"] == {"from_wallet_id": second, "to_wallet_id": first}
    assert all(e["request_id"] for e in entries)
    assert len({e["request_id"] for e in entries}) == len(entries)
    assert "Travel fund" not in str(entries)
    assert "123456" not in str(entries) and "987654" not in str(entries)


@pytest.mark.parametrize("given", ["short", "has space in it", "x" * 65, "a;drop table", ""])
async def test_an_unusable_request_id_is_replaced(client: AsyncClient, given: str) -> None:
    res = await client.get("/health", headers={"X-Request-ID": given})
    assert res.headers["X-Request-ID"] != given
    assert len(res.headers["X-Request-ID"]) == 32


async def test_login_failures_never_contain_what_was_typed(
    client: AsyncClient,
    test_app: tuple[FastAPI, Factory],
    exported: Settings,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _register_and_create_wallet(client, "asha@example.in")
    typed = [("asha@example.in", "Wrong-Secret-1"), ("my-real-password@example.in", "Other-Pw-2")]
    for email, password in typed:
        res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert res.status_code == 401

    unknown, known = await _entries(client, action="auth.login_failed")
    assert known["metadata"] == {"reason": "wrong password"} and known["user_id"] is not None
    assert unknown["metadata"] == {"reason": "unknown account"} and unknown["user_id"] is None
    assert known["actor"] == "anonymous"
    async with test_app[1]() as session:
        stored = (await session.execute(text("SELECT * FROM audit_log"))).mappings().all()
    for secret in ("Wrong-Secret-1", "Other-Pw-2", "asha@", "my-real-password"):
        assert secret not in str([dict(r) for r in stored])
        assert secret not in caplog.text


async def test_feedback_and_undo_are_recorded_once(
    client: AsyncClient,
    test_app: tuple[FastAPI, Factory],
    exported: Settings,  # noqa: F811
) -> None:
    categories = await _seed_categories_and_get_map(test_app[1])
    headers, wallet, _ = await _demo(client, test_app[1], "demo@example.in")
    txn = await _spend(client, headers, wallet, merchant="Zzyzx Corner")
    body = {"transaction_id": str(txn), "category_id": str(categories["Groceries"])}
    answers = [await client.post("/api/v1/ml/feedback", json=body, headers=headers) for _ in "ab"]
    assert all(a.status_code in (200, 201) for a in answers), answers[0].text
    feedback_id = (await _entries(client, headers, action="feedback.submitted"))[0]["target_id"]
    for _ in "ab":
        undone = await client.post(f"/api/v1/ml/feedback/{feedback_id}/undo", headers=headers)
        assert undone.status_code == 200, undone.text

    entries = await _entries(client, headers, action=["feedback.submitted", "feedback.undone"])
    assert [e["action"] for e in entries] == ["feedback.undone", "feedback.submitted"]
    assert entries[1]["metadata"]["label"] == "Groceries"
    assert entries[1]["metadata"]["transaction_id"] == str(txn)
    assert "Zzyzx" not in str(entries)


async def test_model_requests_and_the_trainers_decisions_are_recorded(
    client: AsyncClient,
    test_app: tuple[FastAPI, Factory],
    exported: Settings,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        factories, "_celery_training_dispatcher", lambda _settings: lambda _task, _kwargs: "task-1"
    )
    assert (await client.post("/api/v1/admin/ml/retrain", headers=TOKEN)).status_code == 202
    rollback = await client.post(
        "/api/v1/admin/ml/rollback", json={"to_version": "1"}, headers=TOKEN
    )
    assert rollback.status_code == 202, rollback.text
    for _ in "ab":  # the second run finds every decision recorded already
        await _refresh(test_app[1], exported)

    entries = await _entries(client)
    assert [e["action"] for e in entries if e["actor"] == "operator"] == [
        "model.rollback_requested",
        "model.retrain_requested",
    ]
    decisions = [e for e in entries if e["actor"] == "trainer"]
    assert [e["action"] for e in decisions] == ["model.rejected", "model.registered"]
    assert decisions[0]["at"].startswith("2026-12-12T16:43:26")
    assert decisions[0]["metadata"]["registry_version"] == "2"
    assert "macro-F1 fell" in decisions[0]["metadata"]["reason"]
    assert "someone's shop" not in str(entries)


async def test_demo_seed_and_reset_are_one_entry_each_and_survive_the_purge(
    client: AsyncClient,
    test_app: tuple[FastAPI, Factory],
    exported: Settings,  # noqa: F811
    backups: list[str],
) -> None:
    async with test_app[1]() as session:
        for _ in "ab":
            await build_demo_service(session, _demo_settings()).seed(confirmed=True)
    entries = await _entries(client)
    assert [e["action"] for e in entries] == ["demo.reset", "demo.seeded"]
    assert entries[0]["metadata"]["deleted_rows"] > 0
    assert entries[0]["actor"] == "operator"


async def test_user_a_cannot_read_user_bs_entries(
    client: AsyncClient,
    test_app: tuple[FastAPI, Factory],
    exported: Settings,  # noqa: F811
) -> None:
    a, _, a_id = await _demo(client, test_app[1], "a@example.in")
    b, _ = await _register_and_create_wallet(client, "b@example.in")
    await _refresh(test_app[1], exported)

    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL, headers=b)).status_code == 403
    assert (await client.get(URL, headers={"X-Admin-Token": "wrong"})).status_code == 403
    b_id = await _make_demo(test_app[1], "b@example.in")
    for headers, own, other in ((a, a_id, b_id), (b, b_id, a_id)):
        entries = await _entries(client, headers)
        assert {e["user_id"] for e in entries} == {str(own), None}
        assert {e["target_type"] for e in entries if e["user_id"] is None} == {"model"}
        assert str(other) not in str(entries)
    assert {e["user_id"] for e in await _entries(client)} == {str(a_id), str(b_id), None}
    for method in (client.post, client.put, client.patch, client.delete):
        assert (await method(URL, headers=TOKEN)).status_code == 405


async def test_pages_cover_every_entry_even_at_the_same_instant(
    client: AsyncClient,
    test_app: tuple[FastAPI, Factory],
    exported: Settings,  # noqa: F811
) -> None:
    await _refresh(test_app[1], exported)
    at = (await _entries(client))[0]["at"]
    async with test_app[1]() as session:
        trail = build_audit_trail(session)
        for _ in range(5):
            assert await trail.record(
                AuditAction.DEMO_SEEDED,
                actor=AuditActor.OPERATOR,
                target_type="account",
                at=datetime.fromisoformat(at.replace("Z", "+00:00")),
            )
    seen: list[str] = []
    before: str | None = None
    while True:
        params = {"limit": 2, **({"before": before} if before else {})}
        body = (await client.get(URL, headers=TOKEN, params=params)).json()
        seen += [e["id"] for e in body["entries"]]
        before = body["next_before"]
        if before is None:
            break
    assert len(seen) == len(set(seen)) == 7


async def _one_entry(factory: Factory, user_id: UUID | None = None) -> UUID:
    entry_id = uuid4()
    async with factory() as session:
        assert await build_audit_trail(session).record(
            AuditAction.DEMO_SEEDED,
            actor=AuditActor.OPERATOR,
            target_type="account",
            user_id=user_id,
            entry_id=entry_id,
        )
    return entry_id


async def test_the_database_refuses_to_change_or_remove_an_entry(
    test_app: tuple[FastAPI, Factory],
) -> None:
    entry_id = await _one_entry(test_app[1])
    for statement in (
        update(AuditLogModel).values(action="nothing.happened"),
        update(AuditLogModel).values(created_at=AuditLogModel.created_at, request_id="x"),
        delete(AuditLogModel),
    ):
        async with test_app[1]() as session:
            with pytest.raises(DBAPIError, match="append-only"):
                await session.execute(statement)
    async with test_app[1]() as session:
        row = await session.get(AuditLogModel, entry_id)
        assert row is not None and row.action == "demo.seeded"


async def test_deleting_the_account_keeps_the_entry_without_the_user(
    client: AsyncClient, test_app: tuple[FastAPI, Factory]
) -> None:
    await _register_and_create_wallet(client, "leaver@example.in")
    async with test_app[1]() as session:
        user_id = (await session.execute(select(UserModel.id))).scalar_one()
    entry_id = await _one_entry(test_app[1], user_id)
    async with test_app[1]() as session:
        await session.execute(delete(UserModel).where(UserModel.id == user_id))
        await session.commit()
    async with test_app[1]() as session:
        row = await session.get(AuditLogModel, entry_id)
        assert row is not None and row.user_id is None


async def test_only_known_metadata_is_accepted(test_app: tuple[FastAPI, Factory]) -> None:
    async with test_app[1]() as session:
        trail = build_audit_trail(session)
        for key in ("password", "access_token", "email", "amount_minor", "merchant"):
            with pytest.raises(ValueError, match="not allowed in an audit entry"):
                await trail.record(
                    AuditAction.LOGIN_FAILED,
                    actor=AuditActor.ANONYMOUS,
                    target_type="account",
                    metadata={key: "x"},
                )


async def test_a_lost_entry_does_not_fail_the_action(
    client: AsyncClient,
    test_app: tuple[FastAPI, Factory],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def _broken(self: SqlAlchemyAuditRepository, entry: object) -> bool:
        raise RuntimeError("disk full")

    monkeypatch.setattr(SqlAlchemyAuditRepository, "add", _broken)
    headers, _ = await _register_and_create_wallet(client, "asha@example.in")
    assert len((await client.get("/api/v1/wallets", headers=headers)).json()) >= 1
    assert "Audit entry lost: wallet.created" in caplog.text


def test_the_trail_cannot_update_or_delete() -> None:
    public = {n for n in dir(AuditTrail) if not n.startswith("_")}
    assert public == {"record", "list_entries"}
