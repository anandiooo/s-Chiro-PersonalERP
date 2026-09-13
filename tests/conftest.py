"""Shared pytest fixtures (Phase 0).

Provides an isolated in-memory async SQLite database per test plus a FastAPI
async client with the ``get_session`` dependency overridden. The LLM provider is
never used here. Live PostgreSQL is exercised separately via Docker + Alembic.

Spec reference: section 19.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest

# Import models so their tables are registered on Base.metadata.
from core import audit as _audit_models  # noqa: F401
from core.db_base import Base
from domains.assets import models as _assets_models  # noqa: F401
from domains.documents import models as _documents_models  # noqa: F401
from domains.education import models as _education_models  # noqa: F401
from domains.finance import models as _finance_models  # noqa: F401
from domains.inventory import models as _inventory_models  # noqa: F401
from domains.projects import models as _projects_models  # noqa: F401
from domains.tasks import models as _tasks_models  # noqa: F401
from httpx import ASGITransport, AsyncClient
from infrastructure.database.session import get_session
from infrastructure.memory import models as _memory_models  # noqa: F401
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Fresh in-memory SQLite database with all tables created."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    session = factory()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Async HTTP client with the DB dependency overridden to the test session."""
    from apps.api.main import app

    async def _override_get_session() -> AsyncGenerator[AsyncSession, None]:
        # Reuse the test session; commit so router-created rows persist within the test.
        try:
            yield db_session
            await db_session.commit()
        except Exception:
            await db_session.rollback()
            raise

    app.dependency_overrides[get_session] = _override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
