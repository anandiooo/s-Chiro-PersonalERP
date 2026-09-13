"""FastAPI application factory (Phase 0).

Wires structured logging, a correlation-ID middleware, the ``/health`` endpoint
(with a real DB connectivity check), and the versioned ``/api/v1`` routers.

Spec reference: sections 6, 17, 26.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from core.config import Settings, get_settings
from core.logging import configure_logging, get_logger, set_correlation_id
from domains.assets.router import router as assets_router
from domains.documents.router import router as documents_router
from domains.education.router import router as education_router
from domains.finance.router import router as finance_router
from domains.inventory.router import router as inventory_router
from domains.projects.router import router as projects_router
from domains.tasks.router import router as tasks_router
from fastapi import FastAPI, Request, Response
from infrastructure.automation.scheduler import Scheduler
from infrastructure.calendar.router import router as calendar_router
from infrastructure.database.session import dispose_engine, get_session_factory
from infrastructure.github.router import router as github_router
from infrastructure.notion.router import router as notion_router
from infrastructure.telegram.router import router as telegram_router
from sqlalchemy import text

from apps.agent.router import router as agent_router

logger = get_logger("chiro.api")

CORRELATION_HEADER = "X-Correlation-ID"


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan: logging, optional scheduler, engine disposal."""
    settings: Settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("chiro.startup", extra={"env": settings.env})

    scheduler = _start_scheduler(settings)

    yield

    if scheduler is not None:
        await scheduler.stop()
    await dispose_engine()
    logger.info("chiro.shutdown")


def _start_scheduler(settings: Settings) -> Scheduler | None:
    """Start scheduled automation when enabled (opt-in, single instance only)."""
    if not settings.scheduler_enabled:
        return None

    from infrastructure.automation import JobRunner, build_scheduler, default_notifier

    runner = JobRunner(get_session_factory(), default_notifier())
    scheduler = build_scheduler(runner)
    scheduler.start()
    logger.info("chiro.scheduler_enabled", extra={"jobs": scheduler.jobs()})
    return scheduler



def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title="CHIRO",
        description="Personal Enterprise Operating System (Personal ERP + AI Agent).",
        version="0.1.0",
        debug=settings.debug,
        lifespan=_lifespan,
    )

    @app.middleware("http")
    async def correlation_id_middleware(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        incoming = request.headers.get(CORRELATION_HEADER)
        cid = set_correlation_id(incoming)
        response = await call_next(request)
        response.headers[CORRELATION_HEADER] = cid
        return response

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        """Liveness + DB connectivity check."""
        database = "connected"
        try:
            factory = get_session_factory()
            async with factory() as session:
                await session.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("health.db_unavailable", extra={"error": str(exc)})
            database = "unavailable"
        status = "ok" if database == "connected" else "degraded"
        return {"status": status, "database": database}

    # Versioned domain routers.
    app.include_router(finance_router, prefix="/api/v1")
    app.include_router(projects_router, prefix="/api/v1")
    app.include_router(tasks_router, prefix="/api/v1")
    app.include_router(education_router, prefix="/api/v1")
    app.include_router(assets_router, prefix="/api/v1")
    app.include_router(inventory_router, prefix="/api/v1")
    app.include_router(documents_router, prefix="/api/v1")
    # Agent + channel routers (the agent API is usable without any chat channel).
    app.include_router(agent_router, prefix="/api/v1")
    app.include_router(telegram_router, prefix="/api/v1")
    # External integrations. Each one 404s until it is enabled in configuration.
    app.include_router(github_router, prefix="/api/v1")
    app.include_router(notion_router, prefix="/api/v1")
    app.include_router(calendar_router, prefix="/api/v1")

    return app


app = create_app()
