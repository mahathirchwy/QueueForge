"""FastAPI application factory and ASGI entry point."""

import logging

from fastapi import FastAPI

from queueforge.api.errors import install_error_handlers
from queueforge.api.routes import health_router, router
from queueforge.config import get_settings
from queueforge.repositories.memory import InMemoryJobRepository, InMemoryWorkflowRepository


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Phase 1 API for defining and tracking jobs and workflows. Execution is not implemented.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    app.state.job_repository = InMemoryJobRepository()
    app.state.workflow_repository = InMemoryWorkflowRepository()
    app.include_router(health_router)
    app.include_router(router, prefix=settings.api_prefix)
    install_error_handlers(app)
    return app


app = create_app()
