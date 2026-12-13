# Copyright (c) 2026 Gandharva. All Rights Reserved.
# Proprietary and confidential. See LICENSE in the repository root.

import asyncio
import logging

from celery import Celery  # type: ignore[import-untyped]
from celery.signals import worker_ready  # type: ignore[import-untyped]

from lumen_api.core.config import get_settings


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery(
        "lumen",
        broker=settings.redis_url,
        backend=settings.redis_url,
        include=["lumen_api.workers.ml_tasks", "lumen_api.workers.import_tasks"],
    )
    app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_always_eager=settings.celery_task_always_eager,
        # Sent by the `beat` service. A run that waited a whole interval is superseded by the next.
        beat_schedule={
            "monitor-models": {
                "task": "lumen.ml.monitor_models",
                "schedule": float(settings.model_monitor_interval_seconds),
                "options": {"expires": settings.model_monitor_interval_seconds},
            }
        },
        # Every send also subscribes to the result backend, which by default retries 20 times:
        # with Redis down one send blocked its request for 64-80 s (measured, ADR-0015).
        result_backend_transport_options={
            "retry_policy": {
                "max_retries": 1,
                "interval_start": 0,
                "interval_step": 0.1,
                "interval_max": 0.1,
            }
        },
    )
    return app


celery_app = create_celery_app()


@worker_ready.connect  # type: ignore[untyped-decorator]
def _on_worker_ready(**_kwargs: object) -> None:
    from lumen_api.core.database import create_isolated_session_factory
    from lumen_api.services.factories import warmup_categorizer_from_registry
    from lumen_api.services.ml_service import load_categorizer_bundle

    logging.getLogger("lumen_api.ml").setLevel(logging.INFO)
    settings = get_settings()

    async def _warmup() -> None:
        engine, session_factory = create_isolated_session_factory()
        try:
            async with session_factory() as session:
                await warmup_categorizer_from_registry(session, settings)
        finally:
            await engine.dispose()

    try:
        asyncio.run(_warmup())
    except Exception:
        load_categorizer_bundle(
            model_name=settings.ml_model_name,
            artifact_path=settings.ml_model_artifact_path,
        )

    # Resume import batches a previous worker left unfinished (e.g. killed mid-batch).
    from lumen_api.workers.import_tasks import resume_unfinished_import_batches

    try:
        resume_unfinished_import_batches()
    except Exception:
        logging.getLogger("lumen_api.imports").exception("Import batch resume sweep failed")

    from lumen_api.workers.ml_tasks import request_model_monitoring

    request_model_monitoring()
