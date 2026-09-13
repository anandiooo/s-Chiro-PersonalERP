"""Tests for the memory system (Phase 5)."""

from __future__ import annotations

import pytest
from infrastructure.memory.embeddings import HashingEmbedder, cosine_similarity
from infrastructure.memory.factory import build_memory_store
from infrastructure.memory.store import SqlMemoryStore
from sqlalchemy.ext.asyncio import AsyncSession

from agent.memory.base import MemoryType


def test_hashing_embedder_is_deterministic_and_normalized() -> None:
    embedder = HashingEmbedder()
    first = embedder.embed("suka kopi tanpa gula")
    second = embedder.embed("suka kopi tanpa gula")

    assert first == second
    assert len(first) == embedder.dim
    assert any(value != 0 for value in first)

    norm = sum(value * value for value in first) ** 0.5
    assert norm == pytest.approx(1.0)


def test_hashing_embedder_is_order_insensitive_by_bag_of_words() -> None:
    embedder = HashingEmbedder()
    assert embedder.embed("kopi gula") == embedder.embed("gula kopi")


def test_embedder_handles_empty_text() -> None:
    embedder = HashingEmbedder()
    vector = embedder.embed("")
    assert vector == [0.0] * embedder.dim
    assert cosine_similarity(vector, vector) == 0.0


def test_cosine_similarity_bounds() -> None:
    embedder = HashingEmbedder()
    a = embedder.embed("project chiro")
    assert cosine_similarity(a, a) == pytest.approx(1.0)
    assert cosine_similarity(a, [0.0] * embedder.dim) == 0.0


async def test_store_add_and_search_returns_relevant_memory_first(
    db_session: AsyncSession,
) -> None:
    store = SqlMemoryStore(db_session)
    await store.add("User prefers Indonesian and short answers", MemoryType.PREFERENCE)
    await store.add("Project Chiro targets a 2 vCPU VPS", MemoryType.CONTEXT)
    await store.add("Bought an ESP32 dev board last month", MemoryType.FACT)

    results = await store.search("project chiro vps", limit=1)
    assert len(results) == 1
    assert "2 vCPU VPS" in results[0].content
    assert results[0].memory_type is MemoryType.CONTEXT
    assert results[0].score is not None


async def test_search_is_selective_and_bounded(db_session: AsyncSession) -> None:
    store = SqlMemoryStore(db_session)
    for index in range(10):
        await store.add(f"note number {index}", MemoryType.CONTEXT)

    assert len(await store.search("note", limit=3)) == 3
    assert await store.search("", limit=3) == []
    assert await store.search("note", limit=0) == []


async def test_search_can_filter_by_memory_type(db_session: AsyncSession) -> None:
    store = SqlMemoryStore(db_session)
    await store.add("prefer short answers", MemoryType.PREFERENCE)
    await store.add("goal is a 24/7 assistant", MemoryType.GOAL)

    results = await store.search("answers", limit=5, memory_type=MemoryType.PREFERENCE)
    assert [item.content for item in results] == ["prefer short answers"]


async def test_empty_content_is_not_stored(db_session: AsyncSession) -> None:
    store = SqlMemoryStore(db_session)
    await store.add("   ", MemoryType.CONTEXT)
    assert await store.search("anything", limit=5) == []


async def test_factory_respects_the_enabled_flag(db_session: AsyncSession) -> None:
    from core.config import Settings

    disabled = Settings(memory_enabled=False)
    assert build_memory_store(db_session, settings=disabled) is None

    enabled = Settings(memory_enabled=True)
    store = build_memory_store(db_session, settings=enabled)
    assert isinstance(store, SqlMemoryStore)


async def test_agent_records_a_summary_when_memory_is_enabled(
    db_session: AsyncSession,
) -> None:
    """The memory-update node stores a summary after a real write."""
    from apps.agent.graph import AgentRunner, build_context
    from domains.finance.service import FinanceService

    from agent.permissions.levels import PermissionLevel

    account = await FinanceService(db_session).create_account(name="Cash")
    store = SqlMemoryStore(db_session)
    context = build_context(
        db_session, memory=store, granted=PermissionLevel.EXECUTE, approved=True
    )

    await AgentRunner(context).run("Catat makan 35 ribu.")

    memories = await store.search("catat makan", limit=5)
    assert memories, "a summary should have been stored"
    assert "log_expense" in memories[0].content
    assert account.id is not None


async def test_read_only_turns_are_not_stored_as_memory(
    db_session: AsyncSession,
) -> None:
    from apps.agent.graph import AgentRunner, build_context

    from agent.permissions.levels import PermissionLevel

    store = SqlMemoryStore(db_session)
    context = build_context(db_session, memory=store, granted=PermissionLevel.READ)
    await AgentRunner(context).run("halo")

    # Nothing was written and nothing failed, so there is nothing worth keeping.
    assert await store.search("halo", limit=5) == []


# ---------------------------------------------------------------------------
# pgvector is optional: the ERP schema must migrate on a plain PostgreSQL
# ---------------------------------------------------------------------------


def _compile_embedding_type(use_pgvector: bool, dialect_name: str = "postgresql") -> str:
    """Render the DDL for a table whose embedding column uses the given mode.

    A fresh ``Column`` and ``Table`` per call: a Column is stateful and cannot be
    reused across metadata objects.
    """
    from infrastructure.memory.models import embedding_column_type
    from sqlalchemy import Column, Integer, MetaData, Table
    from sqlalchemy.dialects import postgresql, sqlite
    from sqlalchemy.schema import CreateTable

    dialect = postgresql.dialect() if dialect_name == "postgresql" else sqlite.dialect()
    table = Table(
        "memories",
        MetaData(),
        Column("id", Integer, primary_key=True),
        Column("embedding", embedding_column_type(use_pgvector), nullable=False),
    )
    return str(CreateTable(table).compile(dialect=dialect))


def test_embedding_is_jsonb_on_postgres_when_pgvector_is_disabled() -> None:
    ddl = _compile_embedding_type(use_pgvector=False)
    assert "JSONB" in ddl.upper()
    assert "vector" not in ddl.lower()


def test_embedding_is_native_vector_when_pgvector_is_enabled() -> None:
    ddl = _compile_embedding_type(use_pgvector=True)
    assert "VECTOR(64)" in ddl.upper()


def test_embedding_is_plain_json_on_non_postgres_dialects() -> None:
    """The SQLite test database must keep working in either mode."""
    for use_pgvector in (False, True):
        ddl = _compile_embedding_type(use_pgvector, dialect_name="sqlite")
        assert "JSON" in ddl.upper()
        assert "VECTOR" not in ddl.upper()


async def test_store_defaults_to_the_configured_pgvector_mode(
    db_session: AsyncSession,
) -> None:
    from core.config import Settings

    assert Settings(memory_pgvector=False).memory_pgvector is False
    assert SqlMemoryStore(db_session).use_pgvector is False
    assert SqlMemoryStore(db_session, use_pgvector=True).use_pgvector is True


async def test_native_path_is_not_taken_on_a_non_postgres_dialect(
    db_session: AsyncSession,
) -> None:
    """Even with pgvector requested, SQLite must use the portable path.

    Emitting ``<=>`` against SQLite (or against a JSONB column) would raise, so
    the guard has to check the dialect and not just the setting.
    """
    store = SqlMemoryStore(db_session, use_pgvector=True)
    assert store._uses_native_pgvector() is False

    await store.add("prefers terse answers", MemoryType.PREFERENCE)
    results = await store.search("terse", limit=1)
    assert len(results) == 1


async def test_factory_propagates_the_pgvector_mode(db_session: AsyncSession) -> None:
    from core.config import Settings

    settings = Settings(memory_enabled=True, memory_pgvector=True)
    store = build_memory_store(db_session, settings=settings)
    assert isinstance(store, SqlMemoryStore)
    assert store.use_pgvector is True
