"""Model Health endpoints: exported files in, scoped read-only reports out."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.entities import ReplayLabelWrite
from lumen_api.repositories.models import (
    MlDriftSnapshotModel,
    MlPredictionModel,
    ModelVersionModel,
    UserModel,
)
from lumen_api.repositories.replay_repo import SqlAlchemyReplayRepository
from lumen_api.repositories.user_repo import SqlAlchemyUserDataRepository
from lumen_api.services.factories import (
    build_model_monitoring_service,
    clear_categorizer_cache,
    warmup_categorizer_from_registry,
)
from lumen_api.services.model_catalog import MODELS, ModelCatalog
from lumen_api.services.model_monitoring_service import MonitoringRun
from tests.test_ml_pipeline import _register_and_create_wallet, _seed_categories_and_get_map
from tests.test_model_lifecycle import ADMIN, _artifact, _manifest, _settings

BASE = "/api/v1/admin/models"
REPO = Path(__file__).resolve().parents[3]
TOKEN = {"X-Admin-Token": ADMIN}
LABELS = ["Food & Dining", "Groceries", "Others"]
BANDS = ["auto_apply", "review", "suggest_only"]
REPORTS = (
    "history",
    "drift",
    "online-accuracy",
    "confidence",
    "calibration",
    "evaluation",
)
PATHS = ["", "/categorizer", *(f"/categorizer/{r}" for r in REPORTS)]
Factory = async_sessionmaker[AsyncSession]


@pytest.fixture(autouse=True)
def _fresh_model_cache() -> Iterator[None]:
    clear_categorizer_cache()
    yield
    clear_categorizer_cache()


def _evaluation(version: str, label: str) -> dict[str, Any]:
    counts = {
        "text_length": [50, 50],
        "amount_minor": [50, 50],
        "category": [40, 40, 20],
        "confidence": [10, 90],
    }
    return {
        "schema": 1,
        "registry_version": version,
        "model_version": label,
        "labels": LABELS,
        "bands": BANDS,
        "trained_at": "2026-12-06T07:05:30+00:00",
        "trained_at_basis": "model file",
        "git_commit": f"commit-{version}",
        "mlflow_run_id": f"run-{version}",
        "splits": {
            "validation": {
                "true": [0, 0, 1, 2],
                "predicted": [0, 0, 1, 1],
                "confidence_bp": [9500, 9500, 9500, 5500],
                "band": [0, 0, 0, 1],
            },
            "final_test": {
                "true": [0, 1],
                "predicted": [0, 0],
                "confidence_bp": [9900, 8000],
                "band": [0, 1],
            },
        },
        "reference": {
            "source": "training rows with an amount",
            "rows": 100,
            "features": {
                "text_length": {"kind": "numeric", "edges": [12]},
                "amount_minor": {"kind": "numeric", "edges": [10_000]},
                "category": {"kind": "categorical", "labels": LABELS},
                "confidence": {"kind": "numeric", "edges": [0.5]},
            },
            "counts": {band: counts for band in ("all", *BANDS)},
        },
    }


HISTORY = [
    {
        "at": "2026-12-12T10:20:20+00:00",
        "event": "bootstrap",
        "registry_version": "1",
        "model_version": "v3.0",
        "mlflow_run_id": "run-1",
        "promoted": True,
    },
    {
        "at": "2026-12-12T16:43:26+00:00",
        "event": "retrain",
        "promoted": False,
        "reasons": ["global validation macro-F1 fell by more than bootstrap noise"],
        "registry_version": "2",
        "model_version": "v-candidate",
        "mlflow_run_id": "run-2",
        "eligible_merchants": {"someone's shop": ["Groceries", 4]},
        "feedback_validation": {"p_value": 0.015625, "alpha": 0.05, "passed": True},
        "metrics": {"delta_macro_f1": -0.000139, "raw_feedback_rows": 43},
    },
]


@pytest.fixture
def exported(tmp_path: Path, test_app: tuple[FastAPI, Factory]) -> Settings:
    """A manifest, two versions' evaluation files and a retrain history, as the trainer writes."""
    artifact = tmp_path / "v1.joblib"
    manifest = tmp_path / "production.manifest.json"
    _manifest(manifest, version="1", label="v3.0", artifact=artifact, sha=_artifact(artifact, "1"))
    doc = json.loads(manifest.read_text())
    doc["git_commit"] = "abc123"
    doc["data_hashes"] = {"train.parquet": "d" * 64}
    doc["thresholds"] = {"sha256": "e" * 64, "values": {"version": "3.1", "suggest_floor": 0.55}}
    manifest.write_text(json.dumps(doc))
    evaluations = tmp_path / "evaluations"
    evaluations.mkdir()
    for version, label in (("1", "v3.0"), ("2", "v-candidate")):
        (evaluations / f"{version}.json").write_text(json.dumps(_evaluation(version, label)))
    (tmp_path / "history.jsonl").write_text("\n".join(json.dumps(h) for h in HISTORY) + "\n")
    settings = _settings(manifest, ml_evaluations_dir=str(evaluations))
    test_app[0].dependency_overrides[get_settings] = lambda: settings
    return settings


async def _make_demo(factory: Factory, email: str) -> UUID:
    async with factory() as session:
        await session.execute(
            update(UserModel).where(UserModel.email == email).values(is_demo=True)
        )
        await session.commit()
        stmt = select(UserModel.id).where(UserModel.email == email)
        return UUID(str((await session.execute(stmt)).scalar_one()))


async def _demo(
    client: AsyncClient, factory: Factory, email: str
) -> tuple[dict[str, str], str, UUID]:
    headers, wallet = await _register_and_create_wallet(client, email)
    return headers, wallet, await _make_demo(factory, email)


async def _spend(
    client: AsyncClient,
    headers: dict[str, str],
    wallet: str,
    *,
    merchant: str,
    days_ago: int = 0,
) -> UUID:
    res = await client.post(
        "/api/v1/transactions",
        json={
            "wallet_id": wallet,
            "amount_minor": 5_000,
            "type": "expense",
            "merchant_raw": merchant,
            "occurred_at": (datetime.now(UTC) - timedelta(days=days_ago, minutes=1)).isoformat(),
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return UUID(res.json()["id"])


async def _refresh(factory: Factory, settings: Settings) -> MonitoringRun:
    async with factory() as session:
        return await build_model_monitoring_service(session, settings).refresh()


async def _get(client: AsyncClient, path: str, headers: dict[str, str] = TOKEN) -> Any:
    res = await client.get(BASE + path, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


# --- access -------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", PATHS)
async def test_only_operators_and_the_demo_account_may_read(
    path: str, client: AsyncClient, test_app: tuple[FastAPI, Factory], exported: Settings
) -> None:
    assert (await client.get(BASE + path)).status_code == 401
    assert (await client.get(BASE + path, headers={"X-Admin-Token": "wrong"})).status_code == 403
    headers, _ = await _register_and_create_wallet(client, "someone@example.in")
    refused = await client.get(BASE + path, headers=headers)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "MODEL_HEALTH_DEMO_ONLY"

    await _make_demo(test_app[1], "someone@example.in")
    assert (await client.get(BASE + path, headers=headers)).status_code == 200
    # A wrong token is refused even when a valid session comes with it.
    both = {**headers, "X-Admin-Token": "wrong"}
    assert (await client.get(BASE + path, headers=both)).status_code == 403
    assert (await client.get(BASE + path, headers=TOKEN)).status_code == 200
    for method in (client.post, client.put, client.delete):
        assert (await method(BASE + path, headers=TOKEN)).status_code == 405


async def test_the_demo_account_cannot_reach_the_admin_actions(
    client: AsyncClient, test_app: tuple[FastAPI, Factory], exported: Settings
) -> None:
    headers, _, _ = await _demo(client, test_app[1], "demo@example.in")
    assert (await client.post("/api/v1/admin/ml/retrain", headers=headers)).status_code == 403


# --- models and history -------------------------------------------------------------------------


async def test_models_report_the_manifest_and_the_registry_row(
    client: AsyncClient, test_app: tuple[FastAPI, Factory], exported: Settings
) -> None:
    body = await _get(client, "")
    assert body["scope"] == "all_accounts"
    assert [m["name"] for m in body["models"]] == [
        "categorizer",
        "forecaster",
        "anomaly",
        "recurring",
    ]
    cat = body["models"][0]
    manifest_path = Path(str(exported.ml_model_manifest_path))
    manifest = cat["manifest"]
    assert manifest["manifest_sha256"] == hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    assert (manifest["model_version"], manifest["git_commit"]) == ("v3.0", "abc123")
    assert (manifest["thresholds_version"], manifest["mlflow_run_id"]) == ("3.1", "run-1")
    assert manifest["data_hashes"] == {"train.parquet": "d" * 64}
    assert cat["trained_at"].startswith("2026-12-06") and cat["trained_at_basis"] == "model file"
    assert cat["status"] == "limited_data" and cat["registered"] is None

    # The monitoring run records the live versions once; a second run changes nothing.
    run = await _refresh(test_app[1], exported)
    assert len(run.model_versions_changed) == 4
    assert (await _refresh(test_app[1], exported)).model_versions_changed == []
    registered = (await _get(client, ""))["models"][0]["registered"]
    assert (registered["version"], registered["status"]) == ("v3.0", "active")


async def test_the_other_models_use_their_committed_manifests(
    client: AsyncClient, exported: Settings
) -> None:
    models = {m["name"]: m for m in (await _get(client, ""))["models"]}
    for name in ("forecaster", "anomaly", "recurring"):
        committed = json.loads(
            (REPO / f"ml/artifacts/{name}/production.manifest.json").read_text(encoding="utf-8")
        )
        model = models[name]
        assert model["manifest"]["metrics"] == pytest.approx(committed["metrics"])
        assert model["manifest"]["mlflow_run_id"] == committed["mlflow_run_id"]
        assert model["served_version"] == committed["model_version"]
        assert (model["status"], model["warnings"]) == ("not_monitored", [])
        assert model["trained_at"] is None  # fitted per user, or rules: never trained offline


async def test_every_model_card_can_be_shown(client: AsyncClient, exported: Settings) -> None:
    for spec in MODELS:
        card = (await _get(client, f"/{spec.name}"))["card"]
        for section in ("intended_use", "limitations", "data_sources", "simulated"):
            assert card[section], (spec.name, section)
            assert not any(mark in line for line in card[section] for mark in ("`", "**", "]("))
    assert (await client.get(f"{BASE}/nope", headers=TOKEN)).status_code == 404


async def test_history_has_decisions_gate_metrics_and_run_ids_but_no_merchant(
    client: AsyncClient, exported: Settings
) -> None:
    body = await _get(client, "/categorizer/history")
    rejected, first = body["entries"]
    assert (rejected["decision"], rejected["registry_version"]) == ("rejected", "2")
    assert (rejected["mlflow_run_id"], rejected["git_commit"]) == ("run-2", "commit-2")
    gate = rejected["gate"]
    assert (gate["feedback_p_value"], gate["delta_macro_f1"]) == (0.015625, -0.000139)
    assert (gate["corrections"], gate["corrected_merchants"]) == (43, 1)
    assert gate["min_class_delta"] is None  # not recorded by this run: missing, not zero
    assert (first["decision"], first["gate"]) == ("registered", None)
    assert "someone's shop" not in json.dumps(body)
    assert len((await _get(client, "/categorizer/history?limit=1"))["entries"]) == 1
    (other,) = (await _get(client, "/anomaly/history"))["entries"]
    assert (other["event"], other["decision"], other["gate"]) == ("evaluation", "measured", None)


async def test_a_refused_manifest_makes_the_model_unavailable(
    client: AsyncClient, exported: Settings
) -> None:
    path = Path(str(exported.ml_model_manifest_path))
    path.write_text(path.read_text().replace('"artifact_sha256": "', '"artifact_sha256": "00'))
    cat = (await _get(client, ""))["models"][0]
    assert cat["status"] == "unavailable"
    assert any("hash mismatch" in w for w in cat["warnings"])


async def test_nothing_exported_is_reported_not_invented(
    client: AsyncClient, test_app: tuple[FastAPI, Factory], tmp_path: Path
) -> None:
    bare = _settings(tmp_path / "absent.json", ml_evaluations_dir=str(tmp_path / "absent"))
    test_app[0].dependency_overrides[get_settings] = lambda: bare
    cat = (await _get(client, ""))["models"][0]
    assert (cat["status"], cat["manifest"], cat["trained_at"]) == ("unavailable", None, None)
    assert (await _get(client, "/categorizer/history"))["entries"] == []
    drift = await _get(client, "/categorizer/drift")
    assert drift["monitored"] is False and drift["points"] == [] and drift["reason"]
    for path in ("calibration", "evaluation", "online-accuracy", "confidence"):
        body = await _get(client, f"/categorizer/{path}")
        assert body["available"] is False and body["reason"], path
    assert (await _refresh(test_app[1], bare)).points == 0


# --- stored predictions -------------------------------------------------------------------------


async def test_calibration_and_evaluation_come_from_the_stored_predictions(
    client: AsyncClient, exported: Settings
) -> None:
    body = await _get(client, "/categorizer/calibration")
    assert (body["model_version"], body["versions"]) == ("v3.0", ["2", "1"])
    splits = {s["split"]: s for s in body["splits"]}
    assert splits["validation"]["used_for_calibration"] is True
    assert splits["final_test"]["used_for_calibration"] is False
    assert splits["validation"]["ece"] == pytest.approx(0.75 * 0.05 + 0.25 * 0.55)
    assert splits["final_test"]["ece"] == pytest.approx(0.5 * 0.01 + 0.5 * 0.8)

    body = await _get(client, "/categorizer/evaluation")
    assert (body["split"], body["rows"], body["correct"]) == ("final_test", 2, 1)
    assert body["confusion"] == [[1, 0, 0], [1, 0, 0], [0, 0, 0]]
    food = body["classes"][0]
    assert (food["label"], food["precision"], food["recall"]) == ("Food & Dining", 0.5, 1.0)

    other = await _get(client, "/categorizer/calibration?version=2")
    assert other["model_version"] == "v-candidate"
    missing = f"{BASE}/categorizer/calibration?version=9"
    assert (await client.get(missing, headers=TOKEN)).status_code == 404
    escape = f"{BASE}/categorizer/calibration?version=../production.manifest"
    assert (await client.get(escape, headers=TOKEN)).status_code == 422


# --- drift, confidence and accuracy on live rows ------------------------------------------------


async def _drift_rows(factory: Factory) -> int:
    async with factory() as session:
        stmt = select(func.count(MlDriftSnapshotModel.id))
        return int((await session.execute(stmt)).scalar_one())


async def test_drift_is_stored_per_account_and_for_all_accounts(
    client: AsyncClient, test_app: tuple[FastAPI, Factory], exported: Settings
) -> None:
    _, factory = test_app
    await _seed_categories_and_get_map(factory)
    demo_headers, demo_wallet, demo_id = await _demo(client, factory, "demo@example.in")
    other_headers, other_wallet = await _register_and_create_wallet(client, "other@example.in")
    for i in range(32):  # all short, cheap and unknown to the rules: unlike the reference
        await _spend(client, demo_headers, demo_wallet, merchant="Zxq", days_ago=i % 20)
    await _spend(client, other_headers, other_wallet, merchant="Private Clinic Visit")

    assert (await _refresh(factory, exported)).scopes == 2  # all accounts + the demo account
    mine = await _get(client, "/categorizer/drift", demo_headers)
    everyone = await _get(client, "/categorizer/drift")
    newest = max(p["window_end"] for p in mine["points"])

    def _newest(body: Any) -> dict[str, Any]:
        return {
            p["feature"]: p
            for p in body["points"]
            if p["window_end"] == newest and p["band"] == "all"
        }

    assert {p["live_rows"] for p in _newest(mine).values()} == {32}
    assert {p["live_rows"] for p in _newest(everyone).values()} == {33}
    length = _newest(mine)["text_length"]
    assert length["level"] == "drift" and length["psi"] > 0.2 and length["counts"] == [32, 0]
    assert mine["status"] == "drifting" and mine["drift_threshold"] == 0.2
    assert mine["features"]["category"]["labels"] == LABELS
    cat = (await _get(client, "", demo_headers))["models"][0]
    assert cat["status"] == "drifting" and "text length" in cat["status_reason"]

    # Another demo account sees nothing of this one, and is told why.
    third, _, _ = await _demo(client, factory, "demo2@example.in")
    nothing = await _get(client, "/categorizer/drift", third)
    assert nothing["monitored"] is True and nothing["points"] == []
    assert "live version" in nothing["reason"]
    assert (await _get(client, "", third))["models"][0]["status_reason"] == nothing["reason"]
    assert (await _get(client, "/categorizer/confidence", third))["rows"] == 0
    confidence = await _get(client, "/categorizer/confidence", demo_headers)
    assert confidence["rows"] == 32 == sum(c["rows"] for c in confidence["counts"])

    # Repeating the run replaces the points; a demo reset removes the account's.
    before = await _drift_rows(factory)
    await _refresh(factory, exported)
    assert await _drift_rows(factory) == before
    async with factory() as session:
        purged = await SqlAlchemyUserDataRepository(session).purge_demo_data(demo_id)
    assert await _drift_rows(factory) == before - purged["ml_drift_snapshots"] > 0
    assert (await _get(client, "/categorizer/drift", demo_headers))["points"] == []


async def test_a_users_own_rule_is_not_counted_as_the_models_output(
    client: AsyncClient, test_app: tuple[FastAPI, Factory], exported: Settings
) -> None:
    _, factory = test_app
    categories = await _seed_categories_and_get_map(factory)
    headers, wallet, _ = await _demo(client, factory, "demo@example.in")
    txn = await _spend(client, headers, wallet, merchant="Zxq Traders")
    feedback = {"transaction_id": str(txn), "category_id": str(categories["Groceries"])}
    res = await client.post("/api/v1/ml/feedback", json=feedback, headers=headers)
    assert res.status_code == 201
    await _spend(client, headers, wallet, merchant="Zxq Traders")  # decided by the override
    async with factory() as session:
        stmt = select(func.count(MlPredictionModel.id))
        assert (await session.execute(stmt)).scalar_one() == 2
    assert (await _get(client, "/categorizer/confidence", headers))["rows"] == 1


async def test_online_accuracy_scores_first_predictions_of_this_accounts_replay(
    client: AsyncClient, test_app: tuple[FastAPI, Factory], exported: Settings
) -> None:
    _, factory = test_app
    await _seed_categories_and_get_map(factory)
    labels = {"Swiggy": "Food & Dining", "Blinkit": "Groceries", "Zxq": "Health"}
    demo: dict[str, dict[str, str]] = {}
    for email in ("demo@example.in", "demo2@example.in"):
        headers, wallet, user_id = await _demo(client, factory, email)
        demo[email] = headers
        for i, (merchant, label) in enumerate(labels.items()):
            txn = await _spend(client, headers, wallet, merchant=merchant, days_ago=i * 14)
            write = ReplayLabelWrite(txn, f"k{i}", "final_test", "public", label)
            async with factory() as session:
                await SqlAlchemyReplayRepository(session).add_labels(
                    user_id=user_id, labels=[write]
                )
    body = await _get(client, "/categorizer/online-accuracy", demo["demo@example.in"])
    assert body["basis"] == "replayed demo data" and body["model_versions"] == ["v3.0"]
    bands = {b["band"]: b for b in body["bands"]}
    assert (bands["all"]["rows"], bands["all"]["correct"]) == (3, 2)
    assert bands["all"]["ci_low"] < 2 / 3 < bands["all"]["ci_high"]
    assert sum(p["rows"] for p in body["points"] if p["band"] == "all") == 3
    assert len({p["period_start"] for p in body["points"]}) == 3
    accuracy = bands["review"]["accuracy"]
    assert body["review_band_error_rate"] == (None if accuracy is None else 1 - accuracy)
    everyone = await _get(client, "/categorizer/online-accuracy")
    assert everyone["bands"][0]["rows"] == 6


# --- files --------------------------------------------------------------------------------------


async def test_a_registry_row_whose_file_is_gone_does_not_disable_the_default_model(
    test_app: tuple[FastAPI, Factory], tmp_path: Path
) -> None:
    default = tmp_path / "default.joblib"
    _artifact(default, "default")
    settings = _settings(tmp_path / "absent.json", ml_model_artifact_path=str(default))
    async with test_app[1]() as session:
        session.add(
            ModelVersionModel(
                name=settings.ml_model_name,
                version="v9",
                metrics={},
                artifact_path=str(tmp_path / "deleted.joblib"),
                status="active",
            )
        )
        await session.commit()
        bundle = await warmup_categorizer_from_registry(session, settings)
    assert not bundle.is_fallback


def test_unreadable_files_are_treated_as_missing(tmp_path: Path) -> None:
    (tmp_path / "evaluations").mkdir()
    (tmp_path / "evaluations/1.json").write_text("{not json")
    (tmp_path / "manifest.json").write_text("{}")
    (tmp_path / "history.jsonl").write_text('not json\n[]\n{"event": "rollback"}\n')
    catalog = ModelCatalog(
        root=tmp_path,
        categorizer_manifest=tmp_path / "manifest.json",
        history_path=tmp_path / "history.jsonl",
        evaluations_dir=tmp_path / "evaluations",
    )
    assert catalog.manifest(MODELS[0]) is None and catalog.card(MODELS[0]) is None
    assert catalog.evaluation("1") is None and catalog.evaluation("../manifest") is None
    assert [e.decision for e in catalog.history(MODELS[0])] == ["restored"]
