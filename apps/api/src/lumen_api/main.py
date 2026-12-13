# Copyright (c) 2026 Gandharva. All Rights Reserved.
# Proprietary and confidential. See LICENSE in the repository root.

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lumen_api.api.errors import register_exception_handlers
from lumen_api.api.router import api_router
from lumen_api.core.config import get_settings
from lumen_api.core.database import create_session_factory
from lumen_api.core.request_context import HEADER, RequestIdMiddleware
from lumen_api.services.factories import warmup_categorizer_from_registry
from lumen_api.services.ml_service import load_categorizer_bundle


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    ml_logger = logging.getLogger("lumen_api.ml")
    ml_logger.setLevel(logging.INFO)
    if not ml_logger.handlers and not logging.getLogger().handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
        ml_logger.addHandler(handler)

    settings = get_settings()
    try:
        session_factory = create_session_factory()
        async with session_factory() as session:
            await warmup_categorizer_from_registry(session, settings)
    except Exception:
        load_categorizer_bundle(
            model_name=settings.ml_model_name,
            artifact_path=settings.ml_model_artifact_path,
        )
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[HEADER],
    )
    app.add_middleware(RequestIdMiddleware)

    register_exception_handlers(app)
    app.include_router(api_router)
    return app


app = create_app()
