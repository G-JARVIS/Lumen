import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse

from lumen_api.api.deps import get_current_user, get_ingestion_service, get_replay_service
from lumen_api.api.schemas import (
    PERSONA_PATTERN,
    DemoSimulateRequest,
    ErrorResponse,
    ImportBatchResponse,
    IngestionResultResponse,
    ReplayAccuracyBand,
    ReplayAccuracyResponse,
    ReplayRequest,
    ReplayRunResponse,
    ReplayStreamResponse,
    ReplayStreamStartRequest,
    ReplayTickResponse,
)
from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.entities import ReplayStream, User
from lumen_api.domain.errors import AuthorizationError
from lumen_api.ingestion import SimulatorSource
from lumen_api.services.ingestion_service import IngestionService
from lumen_api.services.replay_service import ReplayService

router = APIRouter(prefix="/api/v1/demo", tags=["demo"])


@router.post(
    "/simulate",
    response_model=IngestionResultResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Generate demo transactions: rows are stored now, categorised in the background",
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def simulate_demo_transactions(
    payload: DemoSimulateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    ingestion_service: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> IngestionResultResponse:
    source = SimulatorSource(
        persona=payload.persona,
        days=payload.days,
        start_date=payload.start_date,
        seed=payload.seed,
    )
    result = await ingestion_service.ingest(
        user_id=current_user.id,
        source=source,
        default_wallet_id=payload.wallet_id,
        filename=f"simulator-{payload.persona}-{payload.days}d-seed{payload.seed}",
        auto_provision_demo_wallets=payload.wallet_id is None,
        demo_persona=payload.persona,
    )
    return IngestionResultResponse(
        batch=ImportBatchResponse.model_validate(result.batch),
        total_rows=result.total_rows,
        imported_rows=result.imported_rows,
        duplicates_skipped=result.duplicates_skipped,
        message=f"duplicates skipped: {result.duplicates_skipped}",
    )


@router.get(
    "/stream",
    summary="Stream simulated transactions via Server-Sent Events when enabled",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
async def stream_demo_transactions(
    current_user: Annotated[User, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    persona: Annotated[str, Query(pattern=PERSONA_PATTERN)] = "balanced",
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    seed: Annotated[int, Query(ge=0, le=2_147_483_647)] = 42,
    interval_seconds: Annotated[float, Query(ge=0.0, le=30.0)] = 2.0,
    max_events: Annotated[int | None, Query(ge=1, le=500)] = None,
) -> StreamingResponse:
    if not settings.demo_stream_enabled:
        raise AuthorizationError(
            code="DEMO_STREAM_DISABLED",
            message="Demo transaction stream is currently disabled.",
        )

    source = SimulatorSource(persona=persona, days=days, seed=seed)
    items = list(source.fetch())
    if max_events is not None:
        items = items[:max_events]

    async def _event_generator() -> AsyncIterator[str]:
        for idx, raw in enumerate(items):
            payload = {
                "user_id": str(current_user.id),
                "occurred_at": raw.occurred_at.isoformat(),
                "amount_minor": raw.amount_minor,
                "type": raw.txn_type.value,
                "merchant_raw": raw.merchant_raw,
                "description": raw.description,
                "wallet_hint": raw.wallet_hint,
                "category_hint": raw.category_hint,
                "external_id": raw.external_id,
            }
            yield f"event: transaction\ndata: {json.dumps(payload)}\n\n"
            if idx < len(items) - 1 and interval_seconds > 0:
                await asyncio.sleep(interval_seconds)

    return StreamingResponse(_event_generator(), media_type="text/event-stream")


# --- Held-out dataset replay (demo account only) ---


def _stream_response(stream: ReplayStream | None) -> ReplayStreamResponse | None:
    return ReplayStreamResponse.model_validate(stream) if stream is not None else None


@router.post(
    "/replay",
    response_model=ReplayRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Replay N days of held-out dataset rows now (simulated timeline, hidden labels)",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
async def replay_heldout_days(
    payload: ReplayRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    replay_service: Annotated[ReplayService, Depends(get_replay_service)],
) -> ReplayRunResponse:
    run = await replay_service.replay_days(
        current_user,
        days=payload.days,
        start_date=payload.start_date,
        seed=payload.seed,
        persona=payload.persona,
    )
    result = run.ingestion
    return ReplayRunResponse(
        batch=ImportBatchResponse.model_validate(result.batch) if result else None,
        total_rows=result.total_rows if result else 0,
        imported_rows=result.imported_rows if result else 0,
        duplicates_skipped=result.duplicates_skipped if result else 0,
        labels_stored=run.labels_stored,
    )


@router.get(
    "/replay/live",
    response_model=ReplayStreamResponse | None,
    summary="State of the paced live replay",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
async def get_replay_stream(
    current_user: Annotated[User, Depends(get_current_user)],
    replay_service: Annotated[ReplayService, Depends(get_replay_service)],
) -> ReplayStreamResponse | None:
    return _stream_response(await replay_service.get_stream(current_user))


@router.post(
    "/replay/live/start",
    response_model=ReplayStreamResponse,
    summary="(Re)start a paced live replay: rows fall due at rows_per_minute from now",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
async def start_replay_stream(
    payload: ReplayStreamStartRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    replay_service: Annotated[ReplayService, Depends(get_replay_service)],
) -> ReplayStreamResponse:
    stream = await replay_service.start_stream(
        current_user, rows_per_minute=payload.rows_per_minute, seed=payload.seed
    )
    return ReplayStreamResponse.model_validate(stream)


@router.post(
    "/replay/live/stop",
    response_model=ReplayStreamResponse | None,
    summary="Stop the paced live replay",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
async def stop_replay_stream(
    current_user: Annotated[User, Depends(get_current_user)],
    replay_service: Annotated[ReplayService, Depends(get_replay_service)],
) -> ReplayStreamResponse | None:
    return _stream_response(await replay_service.stop_stream(current_user))


@router.post(
    "/replay/live/tick",
    response_model=ReplayTickResponse,
    summary="Ingest the live-replay rows that have fallen due (idempotent; the UI polls this)",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
async def tick_replay_stream(
    current_user: Annotated[User, Depends(get_current_user)],
    replay_service: Annotated[ReplayService, Depends(get_replay_service)],
) -> ReplayTickResponse:
    tick = await replay_service.tick(current_user)
    return ReplayTickResponse(
        stream=_stream_response(tick.stream),
        ingested=tick.ingested,
        labels_stored=tick.labels_stored,
        batch_id=UUID(tick.batch_id) if tick.batch_id else None,
    )


@router.get(
    "/replay/accuracy",
    response_model=ReplayAccuracyResponse,
    summary="Online accuracy of first predictions on replayed rows, against the hidden labels",
    responses={401: {"model": ErrorResponse}},
)
async def replay_online_accuracy(
    current_user: Annotated[User, Depends(get_current_user)],
    replay_service: Annotated[ReplayService, Depends(get_replay_service)],
) -> ReplayAccuracyResponse:
    acc = await replay_service.online_accuracy(current_user)
    bands = [
        ReplayAccuracyBand(
            model_version=r.model_version,
            band=r.band,
            rows=r.rows,
            correct=r.correct,
            accuracy=round(r.correct / r.rows, 4) if r.rows else None,
        )
        for r in acc.rows
    ]
    return ReplayAccuracyResponse(
        labelled_rows=acc.labelled_rows,
        scored_rows=sum(b.rows for b in bands),
        bands=bands,
    )
