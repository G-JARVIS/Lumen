from __future__ import annotations

import json
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import joblib  # type: ignore[import-untyped]

from lumen_api.domain.audit import AuditAction, AuditActor
from lumen_api.domain.entities import (
    FeedbackUndoResult,
    FeedbackUndoStatus,
    MlFeedback,
    MlPrediction,
    MlReviewQueueItem,
    PredictionWrite,
    Transaction,
    TransactionType,
)
from lumen_api.domain.errors import ConflictError, NotFoundError, ValidationError
from lumen_api.domain.events import (
    EventBus,
    TransactionCategorized,
    TransactionCreated,
    TransactionUpdated,
)
from lumen_api.domain.repositories import (
    CategoryRepository,
    MlRepository,
    TransactionRepository,
)
from lumen_api.services.audit_service import AuditTrail


def _ensure_repo_root_on_path() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "ml").is_dir():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            return parent
    return current.parents[5]


_ensure_repo_root_on_path()

from ml.features.text import normalize_text  # type: ignore[import-not-found]  # noqa: E402
from ml.models.categorizer.interface import (  # type: ignore[import-not-found]  # noqa: E402
    _BOILERPLATE_TOKENS,
    Categorizer,
    CategorizerThresholds,
    ConfidenceBand,
    assign_confidence_band,
    compute_unseen_score,
    content_tokens,
    is_ambiguous_merchant,
    load_ambiguous_merchants,
    load_categorizer_thresholds,
)
from ml.models.categorizer.rules import RulesCategorizer  # type: ignore[import-not-found]  # noqa: E402

logger = logging.getLogger("lumen_api.ml")
prediction_logger = logging.getLogger("lumen_api.ml.predictions")


@dataclass(slots=True)
class LoadedCategorizerBundle:
    categorizer: Categorizer
    model_name: str
    model_version: str
    train_vocab: frozenset[str]
    is_fallback: bool


@dataclass(slots=True)
class CategorizePredictionResult:
    merchant_norm: str | None
    predicted_label: str
    category_id: UUID | None
    confidence: float
    margin: float
    band: ConfidenceBand
    needs_review: bool
    is_ambiguous: bool
    unseen_score: float
    model_name: str
    model_version: str
    explanation: list[str]
    source: str


@dataclass(frozen=True, slots=True)
class _PredictInput:
    merchant_raw: str | None
    description: str | None
    amount_minor: int | None
    txn_type: TransactionType | str | None


@dataclass(slots=True)
class FeedbackSubmissionResult:
    feedback: MlFeedback
    category_id: UUID
    merchant_norm: str | None
    override_saved: bool
    seen_merchant_saved: bool
    #: False when the same answer was already the latest one (a repeat, nothing changed).
    created: bool = True


def _resolve_path(path_str: str) -> Path:
    p = Path(path_str)
    if p.is_absolute():
        return p
    repo_root = _ensure_repo_root_on_path()
    return repo_root / p


def repo_root() -> Path:
    """Repository root (the directory holding ``ml/``) in the dev tree and in the containers."""
    return _ensure_repo_root_on_path()


def resolve_repo_path(path_str: str) -> Path:
    """An absolute path, or one relative to the repository root."""
    return _resolve_path(path_str)


def _extract_train_vocab(categorizer: Categorizer) -> frozenset[str]:
    vectorizer = getattr(categorizer, "vectorizer", None)
    if vectorizer is None:
        return frozenset()
    transformer_list = getattr(vectorizer, "transformer_list", None)
    if not transformer_list:
        return frozenset()
    vocab_tokens: set[str] = set()
    for name, vec in transformer_list:
        if name == "word":
            raw_vocab = getattr(vec, "vocabulary_", {})
            for tok in raw_vocab:
                if (
                    isinstance(tok, str)
                    and " " not in tok
                    and len(tok) >= 3
                    and tok.isalpha()
                    and tok not in _BOILERPLATE_TOKENS
                ):
                    vocab_tokens.add(tok)
    return frozenset(vocab_tokens)


def rules_fallback_bundle() -> LoadedCategorizerBundle:
    """The deterministic rules layer, served when no model artifact can be loaded."""
    return LoadedCategorizerBundle(
        categorizer=RulesCategorizer(),
        model_name="rules_fallback",
        model_version="fallback-1.0",
        train_vocab=frozenset(),
        is_fallback=True,
    )


def load_categorizer_bundle(
    *,
    model_name: str,
    artifact_path: str,
    model_version: str = "v3.0",
) -> LoadedCategorizerBundle:
    """Load a serialized Categorizer from disk, falling back to RulesCategorizer on error."""
    resolved = _resolve_path(artifact_path)
    try:
        if not resolved.is_file():
            raise FileNotFoundError(f"Model artifact not found: {resolved}")
        loaded = joblib.load(resolved)
        if not isinstance(loaded, Categorizer):
            raise TypeError(f"Loaded artifact at {resolved} does not implement Categorizer.")
        vocab = _extract_train_vocab(loaded)
        logger.info(
            "Loaded ML categorizer %s (%s) from %s (vocab=%d)",
            model_name,
            model_version,
            resolved,
            len(vocab),
        )
        return LoadedCategorizerBundle(
            categorizer=loaded,
            model_name=model_name,
            model_version=model_version,
            train_vocab=vocab,
            is_fallback=False,
        )
    except Exception as exc:
        logger.warning(
            "Failed to load ML categorizer from %s (%s); falling back to RulesCategorizer.",
            resolved,
            exc,
        )
        return rules_fallback_bundle()


def _compute_margin(
    categorizer: Categorizer,
    text: str,
    confidence: float,
    explanation: list[str],
) -> float:
    if explanation and explanation[0].startswith("rule:"):
        if explanation[0] == "rule:unmatched":
            return 0.0
        return 1.0
    proba_fn = getattr(categorizer, "predict_proba_calibrated", None)
    if callable(proba_fn):
        probs_arr = proba_fn([text])
        row = sorted((float(p) for p in probs_arr[0]), reverse=True)
        if len(row) >= 2:
            return max(0.0, min(1.0, row[0] - row[1]))
        if len(row) == 1:
            return max(0.0, min(1.0, row[0]))
    return max(0.0, min(1.0, confidence))


def _direction_for(txn_type: TransactionType | str | None) -> str | None:
    """income -> credit, expense -> debit; anything else (unknown, transfer) -> no restriction."""
    if txn_type is None:
        return None
    value = str(txn_type.value if isinstance(txn_type, TransactionType) else txn_type).lower()
    return {"income": "credit", "expense": "debit"}.get(value)


class MlService:
    """Service for transaction categorization, overrides, feedback, and active learning."""

    def __init__(
        self,
        *,
        ml_repo: MlRepository,
        transaction_repo: TransactionRepository,
        category_repo: CategoryRepository,
        categorizer_bundle: LoadedCategorizerBundle,
        thresholds: CategorizerThresholds | None = None,
        ambiguous_merchants: tuple[str, ...] | None = None,
        thresholds_path: str | None = None,
        mapping_path: str | None = None,
        async_dispatcher: Callable[..., None] | None = None,
        event_bus: EventBus | None = None,
        audit: AuditTrail | None = None,
    ) -> None:
        """``async_dispatcher(user_id, txn_id)`` must enqueue categorisation *followed by*
        insight analysis (a Celery chain); ``event_bus`` receives TransactionCategorized after
        inline categorisation so the inline path keeps the same order."""
        self._event_bus = event_bus
        self._audit = audit
        self._ml = ml_repo
        self._transactions = transaction_repo
        self._categories = category_repo
        self._bundle = categorizer_bundle
        self._thresholds = thresholds or load_categorizer_thresholds(
            _resolve_path(thresholds_path) if thresholds_path else None
        )
        self._ambiguous_merchants = (
            ambiguous_merchants
            if ambiguous_merchants is not None
            else load_ambiguous_merchants(_resolve_path(mapping_path) if mapping_path else None)
        )
        self._async_dispatcher = async_dispatcher

    @property
    def thresholds(self) -> CategorizerThresholds:
        return self._thresholds

    @property
    def model_name(self) -> str:
        return self._bundle.model_name

    @property
    def model_version(self) -> str:
        return self._bundle.model_version

    @property
    def is_fallback(self) -> bool:
        return self._bundle.is_fallback

    def _normalize_merchant(self, merchant_raw: str | None, description: str | None) -> str | None:
        raw = merchant_raw or description or ""
        norm = normalize_text(raw)
        return norm or None

    def _log_prediction(
        self,
        *,
        user_id: UUID,
        txn_id: UUID | None,
        result: CategorizePredictionResult,
    ) -> None:
        payload = {
            "event": "ml_prediction",
            "user_id": str(user_id),
            "txn_id": str(txn_id) if txn_id is not None else None,
            "merchant_norm": result.merchant_norm,
            "model_name": result.model_name,
            "model_version": result.model_version,
            "predicted_label": result.predicted_label,
            "confidence": round(result.confidence, 4),
            "margin": round(result.margin, 4),
            "band": result.band.value,
            "needs_review": result.needs_review,
            "is_ambiguous": result.is_ambiguous,
            "unseen_score": round(result.unseen_score, 4),
            "source": result.source,
        }
        prediction_logger.info(json.dumps(payload, sort_keys=True))

    async def _predict_internal(
        self,
        *,
        user_id: UUID,
        merchant_raw: str | None,
        description: str | None,
        amount_minor: int | None = None,
        txn_type: TransactionType | str | None = None,
    ) -> CategorizePredictionResult:
        (result,) = await self._predict_many(
            user_id=user_id,
            inputs=[_PredictInput(merchant_raw, description, amount_minor, txn_type)],
        )
        return result

    async def _predict_many(
        self, *, user_id: UUID, inputs: Sequence[_PredictInput]
    ) -> list[CategorizePredictionResult]:
        """Predict many rows with ONE model call; per-user state (overrides, seen merchants,
        categories) is loaded once. Each row gets exactly what a one-row call would give it."""
        if not inputs:
            return []
        norms = [self._normalize_merchant(i.merchant_raw, i.description) for i in inputs]
        texts = [(i.merchant_raw or i.description or "").strip() for i in inputs]
        overrides = await self._ml.get_overrides_for_user(
            user_id, [n for n in norms if n is not None]
        )

        results: list[CategorizePredictionResult | None] = [None] * len(inputs)
        model_rows: list[int] = []
        for idx, norm in enumerate(norms):
            override = overrides.get(norm) if norm is not None else None
            if override is None:
                model_rows.append(idx)
                continue
            results[idx] = CategorizePredictionResult(
                merchant_norm=norm,
                predicted_label=override.category_name,
                category_id=override.category_id,
                confidence=1.0,
                margin=1.0,
                band=ConfidenceBand.AUTO_APPLY,
                needs_review=False,
                is_ambiguous=False,
                unseen_score=0.0,
                model_name=self._bundle.model_name,
                model_version=self._bundle.model_version,
                explanation=["override:user_merchant"],
                source="override",
            )

        if model_rows:
            seen_merchants = await self._ml.list_seen_merchants_for_user(user_id)
            categories = {
                c.name.strip().lower(): c.id for c in await self._categories.list_for_user(user_id)
            }
            seen_vocab: set[str] | None = None
            batch_texts = [texts[i] for i in model_rows]
            amounts_raw = [inputs[i].amount_minor for i in model_rows]
            amounts: list[int] | None = (
                [a for a in amounts_raw if a is not None]
                if all(a is not None for a in amounts_raw)
                else None
            )
            # Money in can only be Income/Transfers/Investments/Others, money out never Income:
            # the text-only model cannot see direction, so its label set is restricted by it.
            directions = [_direction_for(inputs[i].txn_type) for i in model_rows]
            preds = self._run_model(batch_texts, amounts, directions)

            for idx, (label, confidence, features, margin, direction_conflict) in zip(
                model_rows, preds, strict=True
            ):
                text, norm = texts[idx], norms[idx]
                rule_matched = bool(
                    features and features[0].startswith("rule:") and features[0] != "rule:unmatched"
                )
                ambiguous = is_ambiguous_merchant(text, self._ambiguous_merchants)
                if (norm is not None and norm in seen_merchants) or rule_matched:
                    unseen_score = 0.0
                else:
                    if seen_vocab is None:
                        seen_vocab = set(self._bundle.train_vocab)
                        for m in seen_merchants:
                            seen_vocab.update(content_tokens(m))
                    unseen_score = compute_unseen_score(text, seen_vocab)

                band = assign_confidence_band(
                    confidence,
                    margin=margin,
                    unseen_score=unseen_score,
                    is_ambiguous=ambiguous,
                    ab_disagree=False,
                    direction_conflict=direction_conflict,
                    thresholds=self._thresholds,
                )
                results[idx] = CategorizePredictionResult(
                    merchant_norm=norm,
                    predicted_label=label,
                    category_id=categories.get(label.strip().lower()),
                    confidence=confidence,
                    margin=margin,
                    band=band,
                    needs_review=band != ConfidenceBand.AUTO_APPLY,
                    is_ambiguous=ambiguous,
                    unseen_score=unseen_score,
                    model_name=self._bundle.model_name,
                    model_version=self._bundle.model_version,
                    explanation=list(features),
                    source="rules" if rule_matched or self._bundle.is_fallback else "ml",
                )

        return [r for r in results if r is not None]

    def _run_model(
        self,
        texts: list[str],
        amounts: list[int] | None,
        directions: list[str | None],
    ) -> list[tuple[str, float, list[str], float, bool]]:
        """(label, confidence, features, margin, direction_conflict) per text, one model call."""
        detailed = getattr(self._bundle.categorizer, "predict_detailed", None)
        if callable(detailed):
            return [
                (
                    str(p.label),
                    float(p.confidence),
                    list(p.top_features),
                    float(p.margin),
                    bool(p.direction_conflict),
                )
                for p in detailed(texts, amounts=amounts, directions=directions)
            ]
        out: list[tuple[str, float, list[str], float, bool]] = []
        for text, (label, confidence, features) in zip(
            texts, self._bundle.categorizer.predict(texts, amounts=amounts), strict=True
        ):
            margin = _compute_margin(self._bundle.categorizer, text, confidence, list(features))
            out.append((str(label), float(confidence), list(features), margin, False))
        return out

    async def predict_live(
        self,
        *,
        user_id: UUID,
        merchant_raw: str | None,
        description: str | None,
        amount_minor: int | None = None,
        txn_type: TransactionType | str | None = None,
    ) -> CategorizePredictionResult:
        """Synchronous prediction path for live suggestions while typing."""
        if not (merchant_raw and merchant_raw.strip()) and not (
            description and description.strip()
        ):
            raise ValidationError(
                code="ML_EMPTY_INPUT",
                message="Either merchant_raw or description must be non-empty.",
            )
        result = await self._predict_internal(
            user_id=user_id,
            merchant_raw=merchant_raw,
            description=description,
            amount_minor=amount_minor,
            txn_type=txn_type,
        )
        self._log_prediction(user_id=user_id, txn_id=None, result=result)
        return result

    async def categorize_transaction(
        self,
        *,
        user_id: UUID,
        transaction_id: UUID,
        force: bool = False,
    ) -> MlPrediction | None:
        """Categorize a transaction, store ml_predictions, and update category/review flag."""
        txn = await self._transactions.get_for_user(user_id, transaction_id)
        if txn is None or txn.type == TransactionType.TRANSFER:
            return None

        if not force:
            existing = await self._ml.get_latest_prediction_for_txn(user_id, transaction_id)
            if existing is not None:
                return existing

        result = await self._predict_internal(
            user_id=user_id,
            merchant_raw=txn.merchant_raw,
            description=txn.description,
            amount_minor=txn.amount_minor,
            txn_type=txn.type,
        )
        prediction = await self._ml.create_prediction(
            user_id=user_id,
            txn_id=txn.id,
            model_name=result.model_name,
            model_version=result.model_version,
            predicted_label=result.predicted_label,
            confidence=result.confidence,
            band=result.band.value,
            margin=result.margin,
            is_ambiguous=result.is_ambiguous,
            unseen_score=result.unseen_score,
            explanation={
                "top_features": result.explanation,
                "source": result.source,
                "band": result.band.value,
            },
        )
        if txn.category_id is None:
            if result.band == ConfidenceBand.AUTO_APPLY and result.category_id is not None:
                await self._ml.set_transaction_classification(
                    user_id=user_id,
                    txn_id=txn.id,
                    category_id=result.category_id,
                    needs_review=False,
                    merchant_norm=result.merchant_norm,
                )
            else:
                await self._ml.set_transaction_classification(
                    user_id=user_id,
                    txn_id=txn.id,
                    category_id=None,
                    needs_review=True,
                    merchant_norm=result.merchant_norm,
                )

        self._log_prediction(user_id=user_id, txn_id=txn.id, result=result)
        return prediction

    async def predicted_txn_ids(self, *, user_id: UUID, txn_ids: Sequence[UUID]) -> set[UUID]:
        """Transactions (of this user) that already have a prediction: the resume point."""
        return await self._ml.list_predicted_txn_ids(user_id, txn_ids)

    async def categorize_many(
        self, *, user_id: UUID, transactions: Sequence[Transaction]
    ) -> list[MlPrediction]:
        """Bulk path for imports: one model call and one commit for the whole chunk.

        Same per-row outcome as ``categorize_transaction`` (transfers skipped; a row that
        already has a category keeps it). Callers skip rows that already have a prediction.
        """
        rows = [
            t for t in transactions if t.user_id == user_id and t.type != TransactionType.TRANSFER
        ]
        if not rows:
            return []
        results = await self._predict_many(
            user_id=user_id,
            inputs=[
                _PredictInput(t.merchant_raw, t.description, t.amount_minor, t.type) for t in rows
            ],
        )
        writes: list[PredictionWrite] = []
        for txn, result in zip(rows, results, strict=True):
            auto = result.band == ConfidenceBand.AUTO_APPLY and result.category_id is not None
            writes.append(
                PredictionWrite(
                    txn_id=txn.id,
                    model_name=result.model_name,
                    model_version=result.model_version,
                    predicted_label=result.predicted_label,
                    confidence=result.confidence,
                    band=result.band.value,
                    margin=result.margin,
                    is_ambiguous=result.is_ambiguous,
                    unseen_score=result.unseen_score,
                    explanation={
                        "top_features": result.explanation,
                        "source": result.source,
                        "band": result.band.value,
                    },
                    apply_classification=txn.category_id is None,
                    category_id=result.category_id if auto else None,
                    needs_review=not auto,
                    merchant_norm=result.merchant_norm,
                )
            )
            self._log_prediction(user_id=user_id, txn_id=txn.id, result=result)
        return await self._ml.save_predictions_bulk(user_id=user_id, writes=writes)

    async def handle_transaction_created(self, event: TransactionCreated) -> None:
        """EventBus handler for TransactionCreated (idempotent).

        Celery path: the dispatcher enqueues categorise -> analyse as one chain.
        Inline path (no broker, or dispatch failed): categorise here, then publish
        TransactionCategorized so analysis runs strictly afterwards.
        """
        if event.type == TransactionType.TRANSFER:
            return
        if self._async_dispatcher is not None:
            try:
                self._async_dispatcher(event.user_id, event.transaction_id)
                return
            except Exception as exc:
                logger.warning(
                    "Celery dispatch failed for txn %s (%s); falling back inline.",
                    event.transaction_id,
                    exc,
                )
        await self.categorize_transaction(
            user_id=event.user_id,
            transaction_id=event.transaction_id,
            force=False,
        )
        if self._event_bus is not None:
            await self._event_bus.publish(
                TransactionCategorized(
                    user_id=event.user_id,
                    transaction_id=event.transaction_id,
                    type=event.type,
                )
            )

    async def handle_transaction_updated(self, event: TransactionUpdated) -> None:
        """EventBus handler for TransactionUpdated; re-predicts when description changes."""
        if event.type == TransactionType.TRANSFER or not event.description_changed:
            return
        if self._async_dispatcher is not None:
            try:
                self._async_dispatcher(event.user_id, event.transaction_id, True)
                return
            except Exception as exc:
                logger.warning(
                    "Celery dispatch failed for updated txn %s (%s); falling back inline.",
                    event.transaction_id,
                    exc,
                )
        await self.categorize_transaction(
            user_id=event.user_id,
            transaction_id=event.transaction_id,
            force=True,
        )

    async def submit_feedback(
        self,
        *,
        user_id: UUID,
        transaction_id: UUID,
        prediction_id: UUID | None = None,
        category_id: UUID | None = None,
        user_label: str | None = None,
    ) -> FeedbackSubmissionResult:
        """Record user correction, update transaction, and store override + seen merchant."""
        txn = await self._transactions.get_for_user(user_id, transaction_id)
        if txn is None:
            raise NotFoundError(
                code="TRANSACTION_NOT_FOUND",
                message="Transaction not found.",
            )

        resolved_cat = None
        if category_id is not None:
            resolved_cat = await self._categories.get_accessible(user_id, category_id)
        elif user_label is not None and user_label.strip():
            target_name = user_label.strip().lower()
            for cat in await self._categories.list_for_user(user_id):
                if cat.name.strip().lower() == target_name:
                    resolved_cat = cat
                    break
        else:
            raise ValidationError(
                code="FEEDBACK_CATEGORY_REQUIRED",
                message="Either category_id or user_label is required.",
            )

        if resolved_cat is None:
            raise NotFoundError(
                code="CATEGORY_NOT_FOUND",
                message="Category not found.",
            )

        pred: MlPrediction | None = None
        if prediction_id is not None:
            pred = await self._ml.get_prediction_for_user(user_id, prediction_id)
            if pred is None or pred.txn_id != transaction_id:
                raise NotFoundError(
                    code="PREDICTION_NOT_FOUND",
                    message="Prediction not found for this transaction.",
                )
        else:
            pred = await self._ml.get_latest_prediction_for_txn(user_id, transaction_id)
            if pred is None:
                pred = await self._ml.create_prediction(
                    user_id=user_id,
                    txn_id=transaction_id,
                    model_name=self._bundle.model_name,
                    model_version=self._bundle.model_version,
                    predicted_label="Others",
                    confidence=0.0,
                    band=ConfidenceBand.SUGGEST_ONLY.value,
                    margin=0.0,
                    is_ambiguous=False,
                    unseen_score=1.0,
                    explanation={"top_features": [], "source": "feedback_baseline"},
                )

        merchant_norm = self._normalize_merchant(txn.merchant_raw, txn.description)
        # One database transaction: the row lock on the transaction serialises a double press, and
        # repeating the latest answer returns that answer instead of writing a duplicate.
        recorded = await self._ml.record_feedback(
            user_id=user_id,
            txn_id=transaction_id,
            prediction_id=pred.id,
            category_id=resolved_cat.id,
            category_name=resolved_cat.name,
            merchant_norm=merchant_norm,
            description=txn.description or txn.merchant_raw,
            predicted_label=pred.predicted_label,
            band=pred.band,
        )
        if recorded is None:
            raise NotFoundError(code="TRANSACTION_NOT_FOUND", message="Transaction not found.")
        feedback, created = recorded
        if created and self._audit is not None:
            await self._audit.record(
                AuditAction.FEEDBACK_SUBMITTED,
                actor=AuditActor.USER,
                target_type="feedback",
                target_id=feedback.id,
                user_id=user_id,
                metadata={
                    "transaction_id": str(transaction_id),
                    "label": resolved_cat.name,
                    "suggested_label": pred.predicted_label,
                },
            )

        return FeedbackSubmissionResult(
            feedback=feedback,
            category_id=resolved_cat.id,
            merchant_norm=merchant_norm,
            override_saved=merchant_norm is not None,
            seen_merchant_saved=merchant_norm is not None,
            created=created,
        )

    async def undo_feedback(self, *, user_id: UUID, feedback_id: UUID) -> FeedbackUndoResult:
        """Reverse one answer: the transaction, merchant rule and seen state go back.

        Repeating an undo returns the same result. Only the latest answer on a transaction can be
        undone (409 otherwise), so undo works as a stack per transaction.
        """
        result = await self._ml.undo_feedback(user_id=user_id, feedback_id=feedback_id)
        if result.status == FeedbackUndoStatus.NOT_FOUND:
            raise NotFoundError(code="FEEDBACK_NOT_FOUND", message="Feedback not found.")
        if result.status == FeedbackUndoStatus.SUPERSEDED:
            raise ConflictError(
                code="FEEDBACK_SUPERSEDED",
                message="A later answer exists for this transaction; undo that one first.",
            )
        if result.status == FeedbackUndoStatus.NOT_UNDOABLE:
            raise ConflictError(
                code="FEEDBACK_NOT_UNDOABLE",
                message="This answer was recorded before undo was available.",
            )
        if result.status == FeedbackUndoStatus.UNDONE and self._audit is not None:
            await self._audit.record(
                AuditAction.FEEDBACK_UNDONE,
                actor=AuditActor.USER,
                target_type="feedback",
                target_id=feedback_id,
                user_id=user_id,
            )
        return result

    async def get_review_queue(
        self,
        *,
        user_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[MlReviewQueueItem], int]:
        """Return low-confidence / needs-review transactions ranked by uncertainty."""
        return await self._ml.list_review_queue_for_user(user_id, limit=limit, offset=offset)
