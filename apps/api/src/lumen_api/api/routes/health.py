from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from lumen_api.core.config import Settings, get_settings
from lumen_api.services.health import get_health_status

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Health check response payload."""

    status: str
    service: str
    environment: str


@router.get("/health", response_model=HealthResponse, status_code=200)
async def health_check(
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    """Return service liveness status."""
    result = get_health_status(
        app_name=settings.app_name,
        environment=settings.app_env,
    )
    return HealthResponse(
        status=result.status,
        service=result.service,
        environment=result.environment,
    )
