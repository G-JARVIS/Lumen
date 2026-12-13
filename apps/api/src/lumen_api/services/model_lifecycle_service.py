"""Categoriser lifecycle from the API's side: request retrains, read their outcome, Model Health.

Training never runs here. A retrain request snapshots the active corrections, applies the
single-tenant K-count rule for reporting, and sends ``lumen.training.retrain_categorizer`` to the
``training`` queue, which only the trainer service consumes. The trainer gates the candidate, moves
the MLflow ``production`` alias and exports the manifest; this process picks the new model up from
the manifest (see ``model_manifest.py``).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lumen_api.core.config import Settings
from lumen_api.domain.audit import AuditAction, AuditActor
from lumen_api.domain.entities import LoadedModelStatus, ReplayAccuracyRow, User
from lumen_api.domain.errors import ConflictError
from lumen_api.domain.repositories import MlRepository, ReplayRepository
from lumen_api.services.audit_service import AuditTrail
from lumen_api.services.ml_service import repo_root

repo_root()  # puts the repository root on sys.path for the stdlib-only rule module below

from ml.models.categorizer.feedback_rule import (  # type: ignore[import-not-found]  # noqa: E402
    FeedbackRecord,
    eligible_feedback_groups,
)

RETRAIN_TASK = "lumen.training.retrain_categorizer"
ROLLBACK_TASK = "lumen.training.rollback"

#: (task name, kwargs) -> task id. Raises when the broker is unreachable.
TrainingDispatcher = Callable[[str, dict[str, Any]], str]


@dataclass(frozen=True, slots=True)
class TrainingTaskState:
    task_id: str
    state: str  # PENDING | STARTED | SUCCESS | FAILURE | ...
    result: dict[str, Any] | None = None
    error: str | None = None


#: task id -> its state.
TaskStatusReader = Callable[[str], TrainingTaskState]


@dataclass(frozen=True, slots=True)
class EligibleMerchant:
    merchant: str
    label: str
    corrections: int


@dataclass(frozen=True, slots=True)
class RetrainRequest:
    task_id: str
    min_corrections: int
    min_merchants: int
    feedback_rows: int
    eligible: list[EligibleMerchant]


@dataclass(frozen=True, slots=True)
class ModelHealth:
    loaded: LoadedModelStatus
    min_corrections: int
    min_merchants: int
    eligible: list[EligibleMerchant]
    corrections: int
    predictions_by_band: dict[str, int]
    labelled_replay_rows: int
    online_accuracy: list[ReplayAccuracyRow]
    history: list[dict[str, Any]] = field(default_factory=list)


def _eligible(records: list[FeedbackRecord], k: int) -> list[EligibleMerchant]:
    groups = eligible_feedback_groups(records, min_corrections=k)
    return [EligibleMerchant(m, label, n) for m, (label, n) in groups.items()]


def read_retrain_history(path: Path, limit: int = 10) -> list[dict[str, Any]]:
    """Newest-first entries of the trainer's retrain history (empty when there is none)."""
    if not path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
    return list(reversed(entries))[:limit]


class ModelLifecycleService:
    def __init__(
        self,
        *,
        settings: Settings,
        ml_repo: MlRepository,
        replay_repo: ReplayRepository,
        dispatcher: TrainingDispatcher,
        status_reader: TaskStatusReader,
        model_status: Callable[[], LoadedModelStatus],
        history_path: Path,
        audit: AuditTrail | None = None,
    ) -> None:
        self._audit = audit
        self._settings = settings
        self._ml = ml_repo
        self._replay = replay_repo
        self._dispatch = dispatcher
        self._status = status_reader
        self._model_status = model_status
        self._history_path = history_path

    def _dispatch_or_conflict(self, task: str, kwargs: dict[str, Any]) -> str:
        try:
            return self._dispatch(task, kwargs)
        except Exception as exc:
            raise ConflictError(
                code="TRAINING_UNAVAILABLE",
                message=f"Could not reach the training queue: {exc}",
            ) from exc

    async def request_retrain(self, *, requested_by: str) -> RetrainRequest:
        """Snapshot the active corrections and queue a retrain for the trainer service.

        The global model learns from every account's corrections; the K-count rule (not the
        number of distinct users) decides which merchants qualify.
        """
        k = self._settings.retrain_min_corrections
        feedback = await self._ml.list_all_feedback()
        records = [
            FeedbackRecord(
                user_id=str(fb.user_id),
                merchant_norm=fb.merchant_norm or (fb.description or ""),
                description=fb.description or (fb.merchant_norm or ""),
                user_label=fb.user_label,
                txn_id=str(fb.txn_id),
            )
            for fb in feedback
            if (fb.description or fb.merchant_norm) and fb.user_label
        ]
        payload = {
            "feedback": [
                {
                    "user_id": r.user_id,
                    "merchant_norm": r.merchant_norm,
                    "description": r.description,
                    "user_label": r.user_label,
                    "txn_id": r.txn_id,
                }
                for r in records
            ],
            "min_corrections": k,
            "min_merchants": self._settings.retrain_min_merchants,
            "requested_by": requested_by,
        }
        task_id = self._dispatch_or_conflict(RETRAIN_TASK, payload)
        await self._record(
            AuditAction.MODEL_RETRAIN_REQUESTED,
            {"task_id": task_id, "feedback_rows": len(records), "reason": requested_by},
        )
        return RetrainRequest(
            task_id=task_id,
            min_corrections=k,
            min_merchants=self._settings.retrain_min_merchants,
            feedback_rows=len(records),
            eligible=_eligible(records, k),
        )

    async def request_rollback(self, *, to_version: str | None) -> str:
        task_id = self._dispatch_or_conflict(ROLLBACK_TASK, {"to_version": to_version})
        await self._record(
            AuditAction.MODEL_ROLLBACK_REQUESTED,
            {"task_id": task_id, "registry_version": to_version or "previous"},
        )
        return task_id

    async def _record(self, action: AuditAction, metadata: dict[str, str | int | None]) -> None:
        """The request only; the trainer's decision is recorded when it is known."""
        if self._audit is not None:
            await self._audit.record(
                action, actor=AuditActor.OPERATOR, target_type="model", metadata=metadata
            )

    def task_state(self, task_id: str) -> TrainingTaskState:
        return self._status(task_id)

    async def model_health(self, user: User) -> ModelHealth:
        """Served model and retrain state, plus this user's own usage and online accuracy."""
        k = self._settings.retrain_min_corrections
        mine = await self._ml.list_feedback_for_user(user.id)
        records = [
            FeedbackRecord(
                user_id=str(fb.user_id),
                merchant_norm=fb.merchant_norm or (fb.description or ""),
                description=fb.description or (fb.merchant_norm or ""),
                user_label=fb.user_label,
                txn_id=str(fb.txn_id),
            )
            for fb in mine
            if (fb.description or fb.merchant_norm) and fb.user_label
        ]
        return ModelHealth(
            loaded=self._model_status(),
            min_corrections=k,
            min_merchants=self._settings.retrain_min_merchants,
            eligible=_eligible(records, k),
            corrections=len(mine),
            predictions_by_band=await self._ml.first_prediction_band_counts(user.id),
            labelled_replay_rows=await self._replay.count_labels(user.id),
            online_accuracy=await self._replay.accuracy_by_version_and_band(user.id),
            # Aggregates only: the history's per-merchant detail spans every account.
            history=[
                {k: v for k, v in entry.items() if k != "eligible_merchants"}
                for entry in read_retrain_history(self._history_path)
            ],
        )
