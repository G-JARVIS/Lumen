"""What the audit log records. Entries are only ever added.

The metadata keys are a closed list, so a password, token, email address, transaction text or amount
cannot end up in an entry by accident: an unknown key is an error, not a new column of data.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class AuditAction(StrEnum):
    FEEDBACK_SUBMITTED = "feedback.submitted"
    FEEDBACK_UNDONE = "feedback.undone"
    MODEL_RETRAIN_REQUESTED = "model.retrain_requested"
    MODEL_ROLLBACK_REQUESTED = "model.rollback_requested"
    MODEL_REGISTERED = "model.registered"
    MODEL_PROMOTED = "model.promoted"
    MODEL_REJECTED = "model.rejected"
    MODEL_RESTORED = "model.restored"
    DEMO_SEEDED = "demo.seeded"
    DEMO_RESET = "demo.reset"
    WALLET_CREATED = "wallet.created"
    WALLET_ARCHIVED = "wallet.archived"
    WALLET_RESTORED = "wallet.restored"
    WALLET_TRANSFERRED = "wallet.transferred"
    LOGIN_FAILED = "auth.login_failed"


class AuditActor(StrEnum):
    USER = "user"
    #: Somebody who is not signed in.
    ANONYMOUS = "anonymous"
    #: The admin token or an operator command.
    OPERATOR = "operator"
    TRAINER = "trainer"


AUDIT_METADATA_KEYS = frozenset(
    {
        "reason",
        "label",
        "suggested_label",
        "transaction_id",
        "from_wallet_id",
        "to_wallet_id",
        "wallet_type",
        "deleted_rows",
        "feedback_rows",
        "registry_version",
        "model_version",
        "mlflow_run_id",
        "task_id",
    }
)
_MAX_VALUE_LENGTH = 200
MetadataValue = str | int


def checked_metadata(metadata: Mapping[str, MetadataValue | None]) -> dict[str, MetadataValue]:
    unknown = set(metadata) - AUDIT_METADATA_KEYS
    if unknown:
        raise ValueError(f"not allowed in an audit entry: {', '.join(sorted(unknown))}")
    return {
        key: value if isinstance(value, int) else str(value)[:_MAX_VALUE_LENGTH]
        for key, value in metadata.items()
        if value is not None
    }


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: UUID
    at: datetime
    action: str
    actor: str
    #: The account the entry is about; None for models, unknown sign-ins and deleted accounts.
    user_id: UUID | None
    target_type: str
    target_id: UUID | None
    request_id: str | None
    metadata: dict[str, MetadataValue]
