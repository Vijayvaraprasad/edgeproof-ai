"""Health endpoint tests."""

import asyncio

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response


async def _get(app: FastAPI, path: str) -> Response:
    """Issue one request directly through the ASGI app without a server thread."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path)


def test_liveness_reports_alive(app: FastAPI) -> None:
    response = asyncio.run(_get(app, "/health/live"))

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}
    assert response.headers["x-request-id"]


def test_liveness_supports_ops_alias(app: FastAPI) -> None:
    response = asyncio.run(_get(app, "/healthz"))

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_readiness_checks_sqlite(app: FastAPI) -> None:
    response = asyncio.run(_get(app, "/health/ready"))

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "dependencies": {"sqlite": "ready"}}


def test_not_found_uses_common_error_envelope(app: FastAPI) -> None:
    response = asyncio.run(_get(app, "/not-a-route"))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "http_error"
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
