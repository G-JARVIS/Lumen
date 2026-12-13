from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

from lumen_api.core.config import get_settings
from lumen_api.core.database import create_isolated_session_factory
from lumen_api.workers.celery_app import celery_app

logger = logging.getLogger("lumen_api.ml")


async def _run_categorize_transaction(
    user_id: UUID, transaction_id: UUID, *, force: bool = False
) -> str | None:
    from lumen_api.services.factories import (
        build_forecast_service,
        build_ml_service,
        warmup_categorizer_from_registry,
    )

    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            bundle = await warmup_categorizer_from_registry(session, settings)
            ml_service = build_ml_service(session, settings, categorizer_bundle=bundle)
            prediction = await ml_service.categorize_transaction(
                user_id=user_id,
                transaction_id=transaction_id,
                force=force,
            )
            # The category feeds the per-category series: queue a (debounced) recompute.
            await build_forecast_service(session, settings).request_refresh(user_id)
            return str(prediction.id) if prediction is not None else None
    finally:
        await engine.dispose()


@celery_app.task(name="lumen.ml.categorize_transaction")  # type: ignore[untyped-decorator]
def categorize_transaction_task(
    user_id: str, transaction_id: str, force: bool = False
) -> str | None:
    """Asynchronously categorize a newly created or updated transaction via Celery."""
    return asyncio.run(
        _run_categorize_transaction(UUID(user_id), UUID(transaction_id), force=force)
    )


async def _run_precompute_forecast(user_id: UUID, *, force: bool = False) -> dict[str, Any]:
    from lumen_api.services.factories import build_forecast_precompute_service

    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            service = build_forecast_precompute_service(session, settings)
            await service.release_refresh_slot(user_id)
            outcome = await service.compute(user_id, force=force)
            return {
                "user_id": str(outcome.user_id),
                "skipped": outcome.skipped,
                "input_hash": outcome.input_hash,
                "model_version": outcome.model_version,
                "history_days": outcome.history_days,
                "series": outcome.series,
                "compute_ms": outcome.compute_ms,
            }
    finally:
        await engine.dispose()


@celery_app.task(  # type: ignore[untyped-decorator]
    name="lumen.ml.precompute_forecast", ignore_result=True
)
def precompute_forecast_task(user_id: str, force: bool = False) -> dict[str, Any]:
    """Fit and store one user's forecast (ADR-0015). Skips the fit when the inputs are unchanged."""
    return asyncio.run(_run_precompute_forecast(UUID(user_id), force=force))


async def _run_request_retrain() -> dict[str, Any]:
    from lumen_api.services.factories import build_model_lifecycle_service

    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            req = await build_model_lifecycle_service(session, settings).request_retrain(
                requested_by="worker"
            )
            return {
                "task_id": req.task_id,
                "feedback_rows": req.feedback_rows,
                "eligible_merchants": len(req.eligible),
            }
    finally:
        await engine.dispose()


@celery_app.task(name="lumen.ml.retrain_categorizer")  # type: ignore[untyped-decorator]
def retrain_categorizer_task() -> dict[str, Any]:
    """Snapshot eligible feedback and hand the retrain to the trainer's ``training`` queue.

    Training itself never runs in the API image (no pandas/MLflow here); see ml/registry/worker.py.
    """
    return asyncio.run(_run_request_retrain())


async def _run_analyze_transaction_insights(user_id: UUID, transaction_id: UUID) -> str | None:
    from lumen_api.services.factories import build_insight_service

    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            insight_service = build_insight_service(session, settings)
            insight = await insight_service.analyze_transaction(
                user_id=user_id,
                transaction_id=transaction_id,
            )
            return str(insight.id) if insight is not None else None
    finally:
        await engine.dispose()


@celery_app.task(name="lumen.ml.analyze_transaction_insights")  # type: ignore[untyped-decorator]
def analyze_transaction_insights_task(user_id: str, transaction_id: str) -> str | None:
    """Asynchronously run anomaly and recurring detectors on TransactionCreated."""
    return asyncio.run(_run_analyze_transaction_insights(UUID(user_id), UUID(transaction_id)))


async def _run_monitor_models() -> dict[str, Any]:
    from lumen_api.services.factories import build_model_monitoring_service

    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            run = await build_model_monitoring_service(session, settings).refresh()
            return {
                "model_versions_changed": run.model_versions_changed,
                "scopes": run.scopes,
                "points": run.points,
            }
    finally:
        await engine.dispose()


@celery_app.task(name="lumen.ml.monitor_models")  # type: ignore[untyped-decorator]
def monitor_models_task() -> dict[str, Any]:
    """Record the live model versions and recompute drift (ADR-0019). Safe to repeat."""
    return asyncio.run(_run_monitor_models())


def request_model_monitoring() -> None:
    """Run the monitoring soon, e.g. after an import. The beat schedule covers a lost request."""
    try:
        monitor_models_task.apply_async(retry=False)
    except Exception:
        logger.warning("Could not queue model monitoring", exc_info=True)
