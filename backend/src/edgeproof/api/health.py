"""Liveness and readiness HTTP endpoints."""

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from edgeproof.domain.health import LivenessResponse, ReadinessResponse
from edgeproof.infrastructure.database import check_database

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


@router.get("/health/live", response_model=LivenessResponse)
@router.get("/healthz", response_model=LivenessResponse, include_in_schema=False)
async def liveness() -> LivenessResponse:
    """Report that the API process is responding."""
    return LivenessResponse()


@router.get("/health/ready", response_model=ReadinessResponse)
@router.get("/readyz", response_model=ReadinessResponse, include_in_schema=False)
async def readiness(request: Request) -> ReadinessResponse | JSONResponse:
    """Report readiness when required local persistence is reachable."""
    try:
        check_database(request.app.state.database_engine)
    except SQLAlchemyError:
        logger.exception(
            "Database readiness probe failed",
            extra={"request_id": getattr(request.state, "request_id", None)},
        )
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "dependencies": {"sqlite": "unavailable"},
                "request_id": getattr(request.state, "request_id", None),
            },
        )
    return ReadinessResponse(dependencies={"sqlite": "ready"})
