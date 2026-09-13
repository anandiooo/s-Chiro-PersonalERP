"""enable pgvector extension

Revision ID: 0001_enable_pgvector
Revises:
Create Date: 2026-09-13

The pgvector extension backs the optional native vector path for memory
(migration 0006). It is created ONLY when ``CHIRO_MEMORY_PGVECTOR`` is on, so a
plain PostgreSQL -- one without the pgvector package installed -- can still run
the entire ERP schema. With the flag off (the default) this migration is a no-op
and the embedding column is JSONB.

Spec reference: sections 11, 18, 28.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
from core.config import get_settings

# revision identifiers, used by Alembic.
revision: str = "0001_enable_pgvector"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if not get_settings().memory_pgvector:
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    if not get_settings().memory_pgvector:
        return
    op.execute("DROP EXTENSION IF EXISTS vector")
