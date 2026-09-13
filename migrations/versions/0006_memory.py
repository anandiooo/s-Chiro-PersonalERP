"""create memories table

Revision ID: 0006_memory
Revises: 0005_assets_inventory
Create Date: 2026-09-13

Hand-written to match infrastructure/memory/models.py. The embedding column is a
pgvector ``vector(64)`` plus an HNSW cosine index ONLY when
``CHIRO_MEMORY_PGVECTOR`` is on; otherwise it is JSONB and similarity search runs
in Python (infrastructure.memory.store). This mirrors
``models.embedding_column_type`` exactly, so the ORM and the schema agree in both
modes and ``alembic revision --autogenerate`` reports an empty diff either way.

The vector width is ``infrastructure.memory.embeddings.MEMORY_VECTOR_DIM``.

Spec reference: sections 11, 18, 28.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from core.config import get_settings
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006_memory"
down_revision: str | None = "0005_assets_inventory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Must stay in sync with infrastructure.memory.embeddings.MEMORY_VECTOR_DIM.
VECTOR_DIM = 64

HNSW_INDEX = "ix_memories_embedding_cosine"

memory_type = postgresql.ENUM(
    "preference",
    "fact",
    "decision",
    "goal",
    "context",
    "conversation_summary",
    name="memory_type",
)


def _embedding_column() -> sa.Column:
    """Embedding column matching the ORM's configured storage mode."""
    if get_settings().memory_pgvector:
        return sa.Column("embedding", Vector(VECTOR_DIM), nullable=False)
    return sa.Column(
        "embedding",
        postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
    )


def upgrade() -> None:
    use_pgvector = get_settings().memory_pgvector
    memory_type.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "memories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "memory_type",
            postgresql.ENUM(name="memory_type", create_type=False),
            nullable=False,
        ),
        _embedding_column(),
        sa.Column("source", sa.String(length=120), nullable=True),
        sa.Column("conversation_id", sa.String(length=120), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_memories_memory_type", "memories", ["memory_type"])
    op.create_index("ix_memories_conversation_id", "memories", ["conversation_id"])

    if use_pgvector:
        # Approximate nearest-neighbour index for cosine distance (pgvector).
        op.execute(
            f"CREATE INDEX {HNSW_INDEX} ON memories "
            "USING hnsw (embedding vector_cosine_ops)"
        )


def downgrade() -> None:
    if get_settings().memory_pgvector:
        op.execute(f"DROP INDEX IF EXISTS {HNSW_INDEX}")
    op.drop_index("ix_memories_conversation_id", table_name="memories")
    op.drop_index("ix_memories_memory_type", table_name="memories")
    op.drop_table("memories")
    memory_type.drop(op.get_bind(), checkfirst=True)
