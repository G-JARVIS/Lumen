import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse

from lumen_api.api.deps import get_current_user, get_ingestion_service
from lumen_api.api.schemas import (
    DemoSimulateRequest,
    ErrorResponse,
    ImportBatchResponse,
    IngestionResultResponse,
)
from lumen_api.core.config import Settings, get_settings
from lumen_api.domain.entities import User
from lumen_api.domain.errors import AuthorizationError
from lumen_api.ingestion import SimulatorSource
from lumen_api.services.ingestion_service import IngestionService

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
    persona: Annotated[str, Query(pattern="^(student|salaried|freelancer)$")] = "salaried",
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
