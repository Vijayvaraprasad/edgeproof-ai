"""Centralized HTTP exception mapping and request correlation middleware."""

import logging
from collections.abc import Mapping, Sequence
from time import perf_counter
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from edgeproof.application.errors import SimulatorDatabaseUnavailable
from edgeproof.infrastructure.audit_journal import JournalConflict, JournalUnavailable

logger = logging.getLogger(__name__)


class RequestContextMiddleware:
    """Attach a server-generated request ID to request state and response headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        started_at = perf_counter()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            logger.info(
                "HTTP request completed",
                extra={
                    "request_id": request_id,
                    "method": scope.get("method", ""),
                    "path": scope.get("path", ""),
                    "status_code": status_code,
                    "duration_ms": round((perf_counter() - started_at) * 1000, 2),
                },
            )


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: Sequence[Mapping[str, Any]] | None = None,
) -> JSONResponse:
    """Build the stable error envelope without echoing submitted values."""
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": getattr(request.state, "request_id", None),
    }
    if details:
        error["details"] = details
    return JSONResponse(status_code=status_code, content={"error": error})


def install_exception_handlers(app: FastAPI) -> None:
    """Register consistent HTTP, validation, and unexpected-error responses."""

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return _error_response(
            request,
            status_code=exc.status_code,
            code="http_error",
            message=message,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details = [
            {"location": list(item["loc"]), "message": item["msg"], "type": item["type"]}
            for item in exc.errors()
        ]
        return _error_response(
            request,
            status_code=422,
            code="validation_error",
            message="Request validation failed",
            details=details,
        )

    @app.exception_handler(OperationalError)
    async def handle_database_unavailable(request: Request, exc: OperationalError) -> JSONResponse:
        logger.error(
            "Database operation unavailable",
            extra={"request_id": getattr(request.state, "request_id", None)},
        )
        return _error_response(
            request,
            status_code=503,
            code="database_unavailable",
            message="The local database is unavailable; no agent action was performed.",
        )

    @app.exception_handler(SimulatorDatabaseUnavailable)
    async def handle_simulator_database_unavailable(
        request: Request, exc: SimulatorDatabaseUnavailable
    ) -> JSONResponse:
        logger.error(
            "Simulator database unavailable during journaled operation",
            extra={"request_id": getattr(request.state, "request_id", None)},
        )
        return _error_response(
            request,
            status_code=503,
            code="database_unavailable",
            message=str(exc),
        )

    @app.exception_handler(JournalUnavailable)
    async def handle_journal_unavailable(request: Request, exc: JournalUnavailable) -> JSONResponse:
        logger.error(
            "Audit journal unavailable; simulator mutation rejected or outcome requires recovery",
            extra={"request_id": getattr(request.state, "request_id", None)},
        )
        return _error_response(
            request,
            status_code=503,
            code="audit_journal_unavailable",
            message=str(exc),
        )

    @app.exception_handler(JournalConflict)
    async def handle_journal_conflict(request: Request, exc: JournalConflict) -> JSONResponse:
        return _error_response(
            request,
            status_code=409,
            code="audit_journal_conflict",
            message=str(exc),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled request error",
            extra={"request_id": getattr(request.state, "request_id", None)},
        )
        return _error_response(
            request,
            status_code=500,
            code="internal_error",
            message="An unexpected error occurred",
        )
