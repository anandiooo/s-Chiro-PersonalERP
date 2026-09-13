"""add idempotency keys to transactions

Revision ID: 0008_idempotency
Revises: 0007_documents
Create Date: 2026-09-13

Spec section 16: "For financial writes, idempotency is important." A retried
request -- a Telegram webhook redelivered, an operator hitting retry, a flaky
mobile client -- must not post the same expense twice.

The key lives on the transaction row rather than in a separate table so the
uniqueness guarantee is a single index on the same row the write creates: two
concurrent attempts cannot both succeed, because the second one violates the
index rather than racing a read-then-write check.

Nullable on purpose: the column only constrains callers who opt in by supplying a
key. PostgreSQL treats NULLs as distinct in a unique index, so the many
key-less rows never collide with each other.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008_idempotency"
down_revision: str | None = "0007_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX_NAME = "uq_transactions_idempotency_key"


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("idempotency_key", sa.String(length=120), nullable=True),
    )
    op.create_index(INDEX_NAME, "transactions", ["idempotency_key"], unique=True)


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="transactions")
    op.drop_column("transactions", "idempotency_key")
