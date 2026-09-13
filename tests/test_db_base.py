"""Unit test for base ORM model defaults (UUID PK + timestamps).

Runs against in-memory async SQLite so it needs no Postgres.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import datetime

import pytest
from core.db_base import Base, BaseModel
from sqlalchemy import String
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Mapped, mapped_column


class _Widget(BaseModel):
    __tablename__ = "widgets_test"

    name: Mapped[str] = mapped_column(String(50), nullable=False)


@pytest.fixture
async def session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory_session = AsyncSession(engine, expire_on_commit=False)
    try:
        yield factory_session
    finally:
        await factory_session.close()
        await engine.dispose()


async def test_base_model_populates_uuid_and_timestamps(session: AsyncSession) -> None:
    widget = _Widget(name="gadget")
    session.add(widget)
    await session.commit()
    await session.refresh(widget)

    assert isinstance(widget.id, uuid.UUID)
    assert isinstance(widget.created_at, datetime)
    assert isinstance(widget.updated_at, datetime)
