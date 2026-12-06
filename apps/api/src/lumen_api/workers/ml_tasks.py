from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

from lumen_api.core.config import get_settings
from lumen_api.core.database import create_isolated_session_factory
from lumen_api.workers.celery_app import celery_app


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
            forecast_service = build_forecast_service(session, settings)
            await forecast_service.invalidate_user_cache(user_id)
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


async def _run_retrain_categorizer(min_distinct_users: int = 3) -> dict[str, Any]:
    from ml.models.categorizer.retrain import (  # type: ignore[import-not-found]
        FeedbackRecord,
        retrain_from_database,
    )

    from lumen_api.repositories.ml_repo import SqlAlchemyMlRepository
    from lumen_api.services.factories import clear_categorizer_cache

    settings = get_settings()
    engine, session_factory = create_isolated_session_factory()
    try:
        async with session_factory() as session:
            ml_repo = SqlAlchemyMlRepository(session)
            feedback_rows = await ml_repo.list_all_feedback()
            active = await ml_repo.get_active_model_version(settings.ml_model_name)
            current_artifact = (
                active.artifact_path
                if active and active.artifact_path
                else settings.ml_model_artifact_path
            )
            records = [
                FeedbackRecord(
                    user_id=str(fb.user_id),
                    merchant_norm=fb.merchant_norm or (fb.description or ""),
                    description=fb.description or (fb.merchant_norm or ""),
                    user_label=fb.user_label,
                )
                for fb in feedback_rows
                if (fb.description or fb.merchant_norm) and fb.user_label
            ]
            result = retrain_from_database(
                feedback_samples=records,
                min_distinct_users=min_distinct_users,
                current_artifact_path=current_artifact,
            )
            if result["promoted"]:
                await ml_repo.promote_model_version(
                    name=settings.ml_model_name,
                    version=str(result["candidate_version"]),
                    metrics={
                        "val_macro_f1": result["candidate_val_macro_f1"],
                        "val_weighted_f1": result["candidate_val_weighted_f1"],
                        "validated_feedback_rows": result["validated_feedback_rows"],
                        "sealed_final_test_report": result["sealed_final_test_report"],
                    },
                    artifact_path=str(result["candidate_artifact_path"]),
                )
                clear_categorizer_cache()
            return dict(result)
    finally:
        await engine.dispose()


@celery_app.task(name="lumen.ml.retrain_categorizer")  # type: ignore[untyped-decorator]
def retrain_categorizer_task(min_distinct_users: int = 3) -> dict[str, Any]:
    """Retrain categorizer on base + validated feedback and promote only if val gate passes."""
    return asyncio.run(_run_retrain_categorizer(min_distinct_users=min_distinct_users))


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
