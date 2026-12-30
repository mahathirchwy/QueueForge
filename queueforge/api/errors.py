"""Consistent API error responses."""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from queueforge.services.jobs import ResourceNotFound

logger = logging.getLogger("queueforge.api")


def error_body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return {"error": error}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        logger.info("request validation failed", extra={"validation_errors": exc.errors()})
        return JSONResponse(
            status_code=422,
            content=jsonable_encoder(error_body("validation_error", "Request validation failed", exc.errors())),
        )

    @app.exception_handler(ResourceNotFound)
    async def not_found(_: Request, exc: ResourceNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content=error_body("not_found", str(exc)))

    @app.exception_handler(ValueError)
    async def invalid_operation(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=409, content=error_body("invalid_operation", str(exc)))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else "http_error"
        return JSONResponse(status_code=exc.status_code, content=error_body(code, str(exc.detail)))
