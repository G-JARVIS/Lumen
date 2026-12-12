"""Model lifecycle from the API: manifest loading (hash check, reload, rollback), /health, the
admin retrain/rollback endpoints with the K-count rule, and user-scoped Model Health."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import joblib
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.api.deps import get_model_lifecycle_service
from lumen_api.core.config import Settings, get_settings
from lumen_api.services.factories import build_model_lifecycle_service, clear_categorizer_cache
from lumen_api.services.ml_service import RulesCategorizer
from lumen_api.services.model_lifecycle_service import TrainingTaskState
from tests.test_ml_pipeline import _register_and_create_wallet, _seed_categories_and_get_map

ADMIN = "admin-token-for-tests-only"


@pytest.fixture(autouse=True)
def _fresh_model_cache() -> Iterator[None]:
    clear_categorizer_cache()
    yield
    clear_categorizer_cache()


def _artifact(path: Path, marker: str) -> str:
    """A loadable Categorizer artifact; ``marker`` makes each file's bytes (and hash) distinct."""
    model = RulesCategorizer()
    model.lumen_test_marker = marker  # type: ignore[attr-defined]
    joblib.dump(model, path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(path: Path, *, version: str, label: str, artifact: Path, sha: str) -> None:
    path.write_text(
        json.dumps(
            {
                "schema": 1,
                "model_name": "lumen-categorizer",
                "registry_version": version,
                "model_version": label,
                "artifact_path": str(artifact),
                "artifact_sha256": sha,
                "mlflow_run_id": f"run-{version}",
                "metrics": {"val_macro_f1": 0.91, "class_delta.Groceries": 0.02},
                "previous_version": None,
            }
        ),
        encoding="utf-8",
    )


def _settings(manifest: Path, **overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "jwt_secret_key": "test-secret-key-for-lumen-pytest-only-32chars",
        "auth_rate_limit_requests": 100,
        "admin_token": SecretStr(ADMIN),
        "ml_model_manifest_path": str(manifest),
        "retrain_history_path": str(manifest.parent / "history.jsonl"),
    }
    base.update(overrides)
    return Settings(**base)


async def test_health_reports_the_manifest_version_and_follows_promotion_and_rollback(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    app, _ = test_app
    manifest = tmp_path / "production.manifest.json"
    v1, v2 = tmp_path / "v1.joblib", tmp_path / "v2.joblib"
    sha1, sha2 = _artifact(v1, "one"), _artifact(v2, "two")
    _manifest(manifest, version="1", label="v3.0", artifact=v1, sha=sha1)
    app.dependency_overrides[get_settings] = lambda: _settings(manifest)

    model = (await client.get("/health")).json()["model"]
    assert model["source"] == "manifest"
    assert (model["model_version"], model["registry_version"]) == ("v3.0", "1")
    assert model["artifact_sha256"] == sha1 and model["mlflow_run_id"] == "run-1"

    # Promotion: the trainer rewrites the manifest; the next request serves version 2.
    _manifest(manifest, version="2", label="v20261212", artifact=v2, sha=sha2)
    model = (await client.get("/health")).json()["model"]
    assert (model["model_version"], model["registry_version"]) == ("v20261212", "2")

    # Rollback: back to version 1, again without a restart.
    _manifest(manifest, version="1", label="v3.0", artifact=v1, sha=sha1)
    assert (await client.get("/health")).json()["model"]["registry_version"] == "1"


async def test_hash_mismatch_is_refused_and_the_last_verified_model_keeps_serving(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    app, _ = test_app
    manifest = tmp_path / "production.manifest.json"
    v1, v2 = tmp_path / "v1.joblib", tmp_path / "v2.joblib"
    sha1 = _artifact(v1, "one")
    _artifact(v2, "two")
    _manifest(manifest, version="1", label="v3.0", artifact=v1, sha=sha1)
    app.dependency_overrides[get_settings] = lambda: _settings(manifest)
    assert (await client.get("/health")).json()["model"]["source"] == "manifest"

    # A manifest whose hash does not match its artifact is refused.
    _manifest(manifest, version="2", label="v-bad", artifact=v2, sha="0" * 64)
    model = (await client.get("/health")).json()["model"]
    assert model["source"] == "manifest_rejected"
    assert "hash mismatch" in model["error"] and "refusing to load" in model["error"]
    assert model["model_version"] == "v3.0"  # still the last verified model


async def test_hash_mismatch_with_no_verified_model_falls_back_to_rules(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    app, _ = test_app
    manifest = tmp_path / "production.manifest.json"
    v1 = tmp_path / "v1.joblib"
    _artifact(v1, "one")
    _manifest(manifest, version="1", label="v3.0", artifact=v1, sha="f" * 64)
    app.dependency_overrides[get_settings] = lambda: _settings(manifest)
    model = (await client.get("/health")).json()["model"]
    assert model["source"] == "manifest_rejected"
    assert model["model_version"] == "fallback-1.0"


async def test_without_a_manifest_the_default_artifact_path_is_used(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    app, _ = test_app
    app.dependency_overrides[get_settings] = lambda: _settings(
        tmp_path / "absent.json", ml_model_artifact_path=str(tmp_path / "absent.joblib")
    )
    model = (await client.get("/health")).json()["model"]
    assert model["source"] == "rules_fallback"


class _FakeQueue:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.fail = fail

    def dispatch(self, task: str, kwargs: dict[str, Any]) -> str:
        if self.fail:
            raise ConnectionError("broker down")
        self.sent.append((task, kwargs))
        return f"task-{len(self.sent)}"

    def status(self, task_id: str) -> TrainingTaskState:
        return TrainingTaskState(
            task_id=task_id, state="SUCCESS", result={"promoted": False, "registry_version": "3"}
        )


def _use_queue(
    app: FastAPI,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    queue: _FakeQueue,
) -> None:
    app.dependency_overrides[get_settings] = lambda: settings

    async def _svc() -> Any:
        async with factory() as session:
            yield build_model_lifecycle_service(
                session, settings, dispatcher=queue.dispatch, status_reader=queue.status
            )

    app.dependency_overrides[get_model_lifecycle_service] = _svc


async def _correct(
    client: AsyncClient, headers: dict[str, str], wallet: str, merchant: str, category: UUID
) -> None:
    txn = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet,
            "amount_minor": 25_000,
            "type": "expense",
            "merchant_raw": merchant,
        },
        headers=headers,
    )
    assert txn.status_code == 201, txn.text
    fb = await client.post(
        "/api/v1/ml/feedback",
        json={"transaction_id": txn.json()["id"], "category_id": str(category)},
        headers=headers,
    )
    assert fb.status_code == 201, fb.text


async def test_admin_retrain_snapshots_feedback_and_applies_the_k_count_rule(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    app, factory = test_app
    cats = await _seed_categories_and_get_map(factory)
    queue = _FakeQueue()
    settings = _settings(tmp_path / "m.json", retrain_min_corrections=3)
    _use_queue(app, factory, settings, queue)
    headers, wallet = await _register_and_create_wallet(client, "k_rule@example.in")
    for _ in range(3):
        await _correct(client, headers, wallet, "Licious Fresh Meat", cats["Groceries"])
    for _ in range(2):
        await _correct(client, headers, wallet, "Namma Yatri Auto", cats["Transport"])

    assert (await client.post("/api/v1/admin/ml/retrain")).status_code == 403  # no token
    res = await client.post("/api/v1/admin/ml/retrain", headers={"X-Admin-Token": ADMIN})
    assert res.status_code == 202, res.text
    body = res.json()
    assert body["task_id"] == "task-1" and body["min_corrections"] == 3
    assert body["feedback_rows"] == 5
    # Only the merchant corrected three times qualifies (one user is enough: single tenant).
    assert [(m["label"], m["corrections"]) for m in body["eligible_merchants"]] == [
        ("Groceries", 3)
    ]
    task, kwargs = queue.sent[0]
    assert task == "lumen.training.retrain_categorizer"
    assert kwargs["min_corrections"] == 3 and len(kwargs["feedback"]) == 5
    # The trainer splits by transaction, so each correction carries its transaction's id.
    assert body["min_merchants"] == kwargs["min_merchants"] == 5
    assert len({row["txn_id"] for row in kwargs["feedback"]} - {""}) == 5

    status = await client.get("/api/v1/admin/ml/tasks/task-1", headers={"X-Admin-Token": ADMIN})
    assert status.json() == {
        "task_id": "task-1",
        "state": "SUCCESS",
        "result": {"promoted": False, "registry_version": "3"},
        "error": None,
    }

    rb = await client.post(
        "/api/v1/admin/ml/rollback", json={"to_version": "1"}, headers={"X-Admin-Token": ADMIN}
    )
    assert rb.status_code == 202
    assert queue.sent[1] == ("lumen.training.rollback", {"to_version": "1"})


async def test_retrain_reports_409_when_the_training_queue_is_unreachable(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    app, factory = test_app
    _use_queue(app, factory, _settings(tmp_path / "m.json"), _FakeQueue(fail=True))
    res = await client.post("/api/v1/admin/ml/retrain", headers={"X-Admin-Token": ADMIN})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "TRAINING_UNAVAILABLE"


async def test_model_health_is_user_scoped(
    test_app: tuple[FastAPI, async_sessionmaker[AsyncSession]],
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    app, factory = test_app
    cats = await _seed_categories_and_get_map(factory)
    manifest = tmp_path / "production.manifest.json"
    v1 = tmp_path / "v1.joblib"
    _manifest(manifest, version="1", label="v3.0", artifact=v1, sha=_artifact(v1, "one"))
    (tmp_path / "history.jsonl").write_text(
        json.dumps(
            {
                "event": "retrain",
                "promoted": True,
                "registry_version": "2",
                "eligible_merchants": {"licious fresh meat": ["Groceries", 3]},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    _use_queue(app, factory, _settings(manifest), _FakeQueue())
    a_headers, a_wallet = await _register_and_create_wallet(client, "health_a@example.in")
    b_headers, _ = await _register_and_create_wallet(client, "health_b@example.in")
    for _ in range(3):
        await _correct(client, a_headers, a_wallet, "Licious Fresh Meat", cats["Groceries"])

    a = (await client.get("/api/v1/ml/model-health", headers=a_headers)).json()
    assert a["loaded"]["model_version"] == "v3.0" and a["loaded"]["registry_version"] == "1"
    assert a["loaded"]["metrics"]["val_macro_f1"] == 0.91
    assert a["corrections"] == 3 and sum(a["predictions_by_band"].values()) == 3
    assert a["correction_rate"] == 1.0
    assert [m["label"] for m in a["eligible_merchants"]] == ["Groceries"]
    assert a["retrain_history"] == [{"event": "retrain", "promoted": True, "registry_version": "2"}]

    b = (await client.get("/api/v1/ml/model-health", headers=b_headers)).json()
    assert b["corrections"] == 0 and b["predictions_by_band"] == {}
    assert b["eligible_merchants"] == [] and b["correction_rate"] is None
    assert "licious" not in json.dumps(b)
