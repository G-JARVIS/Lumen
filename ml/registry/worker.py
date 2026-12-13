"""Celery worker for the ``training`` queue (the ``trainer`` compose service).

The API never imports this module: it sends tasks by name (``lumen.training.*``) with a snapshot
of the eligible feedback, and picks up the result by reloading the exported manifest.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from celery import Celery  # type: ignore[import-not-found,import-untyped,unused-ignore]

from ml.registry import lifecycle

logger = logging.getLogger("lumen.trainer")

_REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

app = Celery("lumen-trainer", broker=_REDIS_URL, backend=_REDIS_URL)
app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_default_queue="training",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    result_expires=7 * 24 * 3600,
    timezone="UTC",
    enable_utc=True,
)

_DATASETS: dict[tuple[tuple[str, int], ...], lifecycle.Datasets] = {}


def _datasets() -> lifecycle.Datasets:
    """Base datasets, cached per worker process until a source file changes."""
    paths = (lifecycle.TRAIN_PATH, lifecycle.VAL_PATH, lifecycle.TEST_PATH, lifecycle.MAPPING_PATH)
    key = tuple((str(p), p.stat().st_mtime_ns) for p in paths)
    if key not in _DATASETS:
        _DATASETS.clear()
        _DATASETS[key] = lifecycle.load_datasets()
    return _DATASETS[key]


def _tell_the_api() -> None:
    """Have the API record the decision now (audit log, live version) instead of at its next
    scheduled run. Losing this message only delays it."""
    try:
        app.send_task("lumen.ml.monitor_models", queue="celery", retry=False)
    except Exception:
        logger.warning("Could not notify the API", exc_info=True)


@app.task(name="lumen.training.retrain_categorizer")  # type: ignore[misc,untyped-decorator,unused-ignore]
def retrain_categorizer(
    feedback: list[dict[str, str]],
    min_corrections: int,
    min_merchants: int | None = None,
    requested_by: str = "api",
) -> dict[str, Any]:
    result = lifecycle.run_retrain(
        feedback,
        min_corrections=min_corrections,
        min_merchants=min_merchants,
        datasets=_datasets(),
        requested_by=requested_by,
    )
    _tell_the_api()
    result.pop("manifest", None)  # the API reads it from disk
    return result


@app.task(name="lumen.training.rollback")  # type: ignore[misc,untyped-decorator,unused-ignore]
def rollback(to_version: str | None = None) -> dict[str, Any]:
    manifest = lifecycle.rollback(to_version=to_version)
    _tell_the_api()
    return {
        "event": "rollback",
        "registry_version": manifest["registry_version"],
        "model_version": manifest["model_version"],
        "previous_version": manifest["previous_version"],
    }
