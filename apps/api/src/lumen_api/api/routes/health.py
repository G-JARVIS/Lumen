from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from lumen_api.core.config import Settings, get_settings
from lumen_api.services.factories import loaded_model_status
from lumen_api.services.health import get_health_status

router = APIRouter(tags=["health"])


class LoadedModelResponse(BaseModel):
    """The categoriser this API process serves. ``source`` is ``manifest`` when it came from the
    trainer's production manifest (hash-verified); ``manifest_rejected`` means the manifest failed
    verification and the last verified model (or the rules fallback) is still served."""

    source: str
    model_name: str
    model_version: str
    registry_version: str | None = None
    artifact_sha256: str | None = None
    mlflow_run_id: str | None = None
    error: str | None = None
    warning: str | None = None
    loaded_at: datetime | None = None


class HealthResponse(BaseModel):
    """Health check response payload."""

    status: str
    service: str
    environment: str
    model: LoadedModelResponse | None = None


@router.get("/health", response_model=HealthResponse, status_code=200)
async def health_check(
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    """Return service liveness status and the loaded model version."""
    result = get_health_status(
        app_name=settings.app_name,
        environment=settings.app_env,
    )
    status = loaded_model_status(settings)
    return HealthResponse(
        status=result.status,
        service=result.service,
        environment=result.environment,
        model=LoadedModelResponse(
            source=status.source,
            model_name=status.model_name,
            model_version=status.model_version,
            registry_version=status.registry_version,
            artifact_sha256=status.artifact_sha256,
            mlflow_run_id=status.mlflow_run_id,
            error=status.error,
            warning=status.warning,
            loaded_at=status.loaded_at,
        ),
    )
