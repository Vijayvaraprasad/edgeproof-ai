"""FastAPI application factory and ASGI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine

from edgeproof.api.agent import router as agent_router
from edgeproof.api.errors import RequestContextMiddleware, install_exception_handlers
from edgeproof.api.health import router as health_router
from edgeproof.api.simulator import router as simulator_router
from edgeproof.config import Settings, get_settings
from edgeproof.infrastructure.audit_journal import AuditJournal
from edgeproof.infrastructure.database import build_engine
from edgeproof.infrastructure.logging import configure_logging


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    """Build the application with injectable settings and SQLAlchemy engine."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings)
    database_engine = engine or build_engine(resolved_settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        database_engine.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.database_engine = database_engine
    app.state.audit_journal = AuditJournal(
        resolved_settings.audit_journal_path,
        resolved_settings.audit_journal_max_bytes,
    )
    from sqlalchemy.orm import sessionmaker

    app.state.session_factory = sessionmaker(bind=database_engine, expire_on_commit=False)
    app.add_middleware(RequestContextMiddleware)
    install_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(simulator_router)
    app.include_router(agent_router)
    return app


app = create_app()
