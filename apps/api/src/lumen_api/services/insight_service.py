from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, tzinfo
from pathlib import Path
from uuid import UUID

from lumen_api.domain.entities import (
    Insight,
    InsightFeedbackRecord,
    RecurringCandidateEntity,
    Transaction,
    TransactionFilter,
    TransactionType,
)
from lumen_api.domain.errors import NotFoundError, ValidationError
from lumen_api.domain.events import TransactionCategorized
from lumen_api.domain.repositories import (
    CategoryRepository,
    InsightRepository,
    RecurringRepository,
    TransactionRepository,
    UserRepository,
)
from lumen_api.services.timezones import event_day_window_utc, resolve_timezone

__all__ = ["InsightService", "event_day_window_utc"]


def _ensure_repo_root_on_path() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "ml").is_dir():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            return parent
    return current.parents[5]


_ensure_repo_root_on_path()

from ml.features.text import extract_merchant  # type: ignore[import-not-found]  # noqa: E402
from ml.models.anomaly.combined import (  # type: ignore[import-not-found]  # noqa: E402
    CombinedAnomalyDetector,
)
from ml.models.anomaly.interface import (  # type: ignore[import-not-found]  # noqa: E402
    AnomalyScore,
    AnomalyThresholds,
    AnomalyTxn,
    load_anomaly_thresholds,
    severity_from_score,
)
from ml.models.anomaly.rules import (  # type: ignore[import-not-found]  # noqa: E402
    DuplicateChargeDetector,
)
from ml.models.anomaly.velocity import (  # type: ignore[import-not-found]  # noqa: E402
    VelocityBurstDetector,
)
from ml.models.anomaly.zscore import (  # type: ignore[import-not-found]  # noqa: E402
    RobustZScoreDetector,
)
from ml.models.recurring.detector import (  # type: ignore[import-not-found]  # noqa: E402
    RecurringDetector,
    should_suppress_amount_anomaly,
)
from ml.models.recurring.interface import (  # type: ignore[import-not-found]  # noqa: E402
    RecurringCandidate,
    RecurringThresholds,
    RecurringTxn,
    load_recurring_thresholds,
)

logger = logging.getLogger("lumen_api.ml.insights")


class _DisabledIfDetector:
    """No-op IF component for Frugal Union (Z-Score + Duplicate + Velocity)."""

    model_name = "disabled_if"

    def score(self, target: AnomalyTxn, history: list[AnomalyTxn]) -> AnomalyScore:
        _ = (target, history)
        return AnomalyScore(
            score=0.0,
            is_flagged=False,
            severity="low",
            anomaly_reason_type="normal",
            reasons=(),
            contributions={},
            low_confidence=False,
            config_version="1.0",
        )


@dataclass(slots=True)
class _AnalysisContext:
    history_rows: list[tuple[UUID, datetime, int, str, str, str]]
    cat_map: dict[UUID, str]
    confirmed_merchants: set[str]
    active_rec_cands: list[RecurringCandidate]
    tz: tzinfo


class InsightService:
    """Application service for anomaly insights and recurring payment detection."""

    def __init__(
        self,
        *,
        insight_repo: InsightRepository,
        recurring_repo: RecurringRepository,
        transaction_repo: TransactionRepository,
        category_repo: CategoryRepository,
        user_repo: UserRepository,
        anomaly_thresholds: AnomalyThresholds | None = None,
        recurring_thresholds: RecurringThresholds | None = None,
    ) -> None:
        self._insights = insight_repo
        self._recurring = recurring_repo
        self._transactions = transaction_repo
        self._categories = category_repo
        self._users = user_repo
        self._anom_cfg = anomaly_thresholds or load_anomaly_thresholds()
        self._rec_cfg = recurring_thresholds or load_recurring_thresholds()

        self._anom_detector = CombinedAnomalyDetector(
            zscore_detector=RobustZScoreDetector(thresholds=self._anom_cfg),
            iforest_detector=_DisabledIfDetector(),
            duplicate_detector=DuplicateChargeDetector(thresholds=self._anom_cfg),
            velocity_detector=VelocityBurstDetector(thresholds=self._anom_cfg),
            thresholds=self._anom_cfg,
        )
        self._rec_detector = RecurringDetector(thresholds=self._rec_cfg)

    async def _user_timezone(self, user_id: UUID) -> tzinfo:
        user = await self._users.get_by_id(user_id)
        return resolve_timezone(user.timezone if user is not None else None)

    async def _load_user_history(
        self, user_id: UUID, *, limit: int = 500
    ) -> list[tuple[UUID, datetime, int, str, str, str]]:
        cats = await self._categories.list_for_user(user_id)
        cat_map = {c.id: c.name for c in cats}

        batch, has_more = await self._transactions.list_for_user(
            user_id=user_id,
            filters=TransactionFilter(type=TransactionType.EXPENSE),
            limit=min(limit, 100),
        )
        items = list(batch)
        while has_more and len(items) < limit and items:
            last = items[-1]
            batch, has_more = await self._transactions.list_for_user(
                user_id=user_id,
                filters=TransactionFilter(type=TransactionType.EXPENSE),
                cursor_occurred_at=last.occurred_at,
                cursor_id=last.id,
                limit=100,
            )
            items.extend(batch)

        items.sort(key=lambda t: t.occurred_at)
        out: list[tuple[UUID, datetime, int, str, str, str]] = []
        for t in items:
            raw = t.merchant_norm or t.merchant_raw or t.description or ""
            m_norm = extract_merchant(raw)
            c_name = cat_map.get(t.category_id, "Others") if t.category_id else "Others"
            out.append((t.id, t.occurred_at, t.amount_minor, m_norm, c_name, "upi"))
        return out

    async def _build_context(self, user_id: UUID) -> _AnalysisContext:
        """Everything one analysis pass needs, loaded once: expense history (oldest first),
        recurring candidates (re-detected and upserted from that history), and the timezone."""
        history_rows = await self._load_user_history(user_id)
        rec_txns = [
            RecurringTxn(occurred_at=dt, amount_minor=amt, merchant_norm=m_norm)
            for _tid, dt, amt, m_norm, _cat, _w in history_rows
        ]
        for cand in self._rec_detector.detect(rec_txns):
            await self._recurring.upsert_detected_for_user(
                user_id=user_id,
                merchant_norm=cand.merchant_norm,
                interval=cand.interval,
                amount_minor=cand.typical_amount_minor,
                annualised_cost_minor=cand.annualised_cost_minor,
                expected_next_date=cand.expected_next_date,
                confidence=cand.confidence,
                is_variable=cand.is_variable,
                occurrence_count=cand.occurrence_count,
                reason=cand.reason,
                config_version=cand.config_version,
            )

        stored_cands = await self._recurring.list_for_user(user_id)
        cats = await self._categories.list_for_user(user_id)
        return _AnalysisContext(
            history_rows=history_rows,
            cat_map={c.id: c.name for c in cats},
            confirmed_merchants={c.merchant_norm for c in stored_cands if c.status == "confirmed"},
            active_rec_cands=[
                RecurringCandidate(
                    merchant_norm=c.merchant_norm,
                    interval=c.interval,
                    confidence=c.confidence,
                    expected_next_date=c.expected_next_date,
                    typical_amount_minor=c.amount_minor,
                    annualised_cost_minor=c.annualised_cost_minor,
                    is_variable=c.is_variable,
                    occurrence_count=c.occurrence_count,
                    reason=c.reason,
                    config_version=c.config_version,
                )
                for c in stored_cands
                if c.status != "rejected"
            ],
            tz=await self._user_timezone(user_id),
        )

    async def analyze_transaction(self, *, user_id: UUID, transaction_id: UUID) -> Insight | None:
        """Run recurring + anomaly detection on a newly created transaction (idempotent)."""
        txn = await self._transactions.get_for_user(user_id, transaction_id)
        if txn is None or txn.type != TransactionType.EXPENSE:
            return None
        ctx = await self._build_context(user_id)
        return await self._score_and_store(user_id, txn, ctx)

    async def analyze_batch(
        self, *, user_id: UUID, transactions: Sequence[Transaction]
    ) -> list[Insight]:
        """Analyse many new transactions in ONE pass (imports).

        Same result as calling ``analyze_transaction`` on each expense in date order: history,
        recurring detection and the timezone are loaded once instead of once per row, and each
        expense is scored against the history before it with the same suppression, feedback
        weight, per-transaction dedupe and per-day cap (the cap counts insights created earlier
        in the pass, because each is stored before the next is scored).
        """
        expenses = sorted(
            (t for t in transactions if t.user_id == user_id and t.type == TransactionType.EXPENSE),
            key=lambda t: (t.occurred_at, str(t.id)),
        )
        if not expenses:
            return []
        ctx = await self._build_context(user_id)
        created: list[Insight] = []
        for txn in expenses:
            insight = await self._score_and_store(user_id, txn, ctx)
            if insight is not None:
                created.append(insight)
        return created

    async def _score_and_store(
        self, user_id: UUID, txn: Transaction, ctx: _AnalysisContext
    ) -> Insight | None:
        transaction_id = txn.id
        history_rows = ctx.history_rows
        # Build prior history (strictly before or excluding target txn_id)
        target_row = next((r for r in history_rows if r[0] == transaction_id), None)
        if target_row is None:
            raw = txn.merchant_norm or txn.merchant_raw or txn.description or ""
            m_norm = extract_merchant(raw)
            c_name = ctx.cat_map.get(txn.category_id, "Others") if txn.category_id else "Others"
            target_atxn = AnomalyTxn(
                txn_id=str(txn.id),
                occurred_at=txn.occurred_at,
                amount_minor=txn.amount_minor,
                merchant_norm=m_norm,
                category=c_name,
            )
        else:
            target_atxn = AnomalyTxn(
                txn_id=str(target_row[0]),
                occurred_at=target_row[1],
                amount_minor=target_row[2],
                merchant_norm=target_row[3],
                category=target_row[4],
                wallet_type=target_row[5],
            )

        prior_history = [
            AnomalyTxn(
                txn_id=str(tid),
                occurred_at=dt,
                amount_minor=amt,
                merchant_norm=m_norm,
                category=cat,
                wallet_type=w,
            )
            for tid, dt, amt, m_norm, cat, w in history_rows
            if tid != transaction_id and dt <= target_atxn.occurred_at
        ]

        res = self._anom_detector.score(target_atxn, prior_history)

        # Check recurring suppression for amount-based anomalies
        suppressed, rec_reason = should_suppress_amount_anomaly(
            merchant_norm=target_atxn.merchant_norm,
            amount_minor=target_atxn.amount_minor,
            occurred_date=target_atxn.occurred_at.date(),
            recurring_candidates=ctx.active_rec_cands,
            confirmed_merchants=ctx.confirmed_merchants,
            thresholds=self._rec_cfg,
        )

        reasons = list(res.reasons)
        is_flagged = res.is_flagged
        score = res.score
        anomaly_type = res.anomaly_reason_type

        if suppressed and anomaly_type == "amount_spike":
            is_flagged = False
        elif rec_reason and not is_flagged:
            # Recurring price change / off-cycle alert
            is_flagged = True
            score = max(score, 0.75)
            anomaly_type = "recurring_price_change"
            reasons.append(rec_reason)
        elif rec_reason and rec_reason not in reasons:
            reasons.append(rec_reason)

        if not is_flagged or not reasons:
            return None

        # Per-user feedback down-weighting for dismissed anomaly types
        weight = await self._insights.get_anomaly_weight(user_id, anomaly_type)
        adjusted_score = score * weight
        if adjusted_score < 0.50:
            return None

        insight_type = f"anomaly_{anomaly_type}"
        # Idempotency / deduplication per transaction
        if await self._insights.exists_for_txn_type(user_id, transaction_id, insight_type):
            return None

        # Enforce per-user daily alert cap on the transaction's calendar day in the user's
        # timezone (not wall-clock time), so backdated imports are capped per event day.
        tz = ctx.tz
        start_utc, end_utc = event_day_window_utc(target_atxn.occurred_at, tz)
        day_count = await self._insights.count_for_user_txn_window(user_id, start_utc, end_utc)
        if day_count >= self._anom_cfg.daily_alert_cap_per_user:
            logger.info(
                "Daily alert cap reached for user=%s on %s; suppressing insight.",
                user_id,
                start_utc.astimezone(tz).date(),
            )
            return None

        payload: dict[str, object] = {
            "reasons": reasons,
            "contributions": res.contributions,
            "score": round(adjusted_score, 4),
            "anomaly_type": anomaly_type,
            "low_confidence": res.low_confidence,
            "config_version": self._anom_cfg.version,
            "merchant_norm": target_atxn.merchant_norm,
            "amount_minor": target_atxn.amount_minor,
        }
        return await self._insights.create_for_user(
            user_id=user_id,
            txn_id=transaction_id,
            insight_type=insight_type,
            severity=severity_from_score(adjusted_score),
            payload=payload,
        )

    async def handle_transaction_categorized(self, event: TransactionCategorized) -> None:
        """Inline-path handler: runs only after categorisation has completed.

        (The Celery path runs analysis as the second step of the categorise -> analyse chain.)
        """
        if event.type != TransactionType.EXPENSE:
            return
        await self.analyze_transaction(
            user_id=event.user_id,
            transaction_id=event.transaction_id,
        )

    async def list_insights(
        self,
        *,
        user_id: UUID,
        insight_type: str | None = None,
        status: str | None = None,
        severity: str | None = None,
        limit: int = 50,
    ) -> list[Insight]:
        return await self._insights.list_for_user(
            user_id,
            insight_type=insight_type,
            status=status,
            severity=severity,
            limit=limit,
        )

    async def submit_feedback(
        self,
        *,
        user_id: UUID,
        insight_id: UUID,
        feedback: str,
    ) -> InsightFeedbackRecord:
        if feedback not in ("correct", "not_useful", "dismiss"):
            raise ValidationError(
                code="INVALID_INSIGHT_FEEDBACK",
                message="Feedback must be one of: correct, not_useful, dismiss.",
            )
        insight = await self._insights.get_for_user(user_id, insight_id)
        if insight is None:
            raise NotFoundError(
                code="INSIGHT_NOT_FOUND",
                message="Insight not found.",
            )

        new_status = "dismissed" if feedback == "dismiss" else feedback
        anomaly_type = str(insight.payload.get("anomaly_type", insight.type))
        # Idempotent: repeating the latest answer (a double press, a retry) writes nothing and
        # does not lower the anomaly weight a second time.
        record = await self._insights.record_feedback(
            user_id=user_id,
            insight_id=insight_id,
            feedback=feedback,
            status=new_status,
            anomaly_type=anomaly_type,
            downweight_factor=0.80 if feedback in ("dismiss", "not_useful") else None,
        )
        if record is None:
            raise NotFoundError(code="INSIGHT_NOT_FOUND", message="Insight not found.")
        return record

    async def list_recurring_detected(
        self, *, user_id: UUID, status: str | None = None
    ) -> list[RecurringCandidateEntity]:
        return await self._recurring.list_for_user(user_id, status=status)

    async def confirm_recurring(
        self, *, user_id: UUID, candidate_id: UUID
    ) -> RecurringCandidateEntity:
        updated = await self._recurring.update_status_for_user(user_id, candidate_id, "confirmed")
        if updated is None:
            raise NotFoundError(
                code="RECURRING_CANDIDATE_NOT_FOUND",
                message="Recurring candidate not found.",
            )
        return updated

    async def reject_recurring(
        self, *, user_id: UUID, candidate_id: UUID
    ) -> RecurringCandidateEntity:
        updated = await self._recurring.update_status_for_user(user_id, candidate_id, "rejected")
        if updated is None:
            raise NotFoundError(
                code="RECURRING_CANDIDATE_NOT_FOUND",
                message="Recurring candidate not found.",
            )
        return updated
