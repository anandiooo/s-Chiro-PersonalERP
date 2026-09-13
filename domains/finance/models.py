"""Finance ORM models (Phase 1).

Design rules (spec 7.1):
- Monetary amounts are ``NUMERIC(18, 2)`` mapped to ``Decimal`` -- never float.
- ``TransactionType`` distinguishes income / expense / transfer so a transfer is
  never miscounted as income. ``counterparty_account_id`` links the two legs of a
  transfer, keeping the schema ready to evolve toward double-entry accounting.

Spec reference: sections 7.1, 14, 18.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date
from decimal import Decimal

from core.audit import AuditLog  # noqa: F401  (re-exported for backward compat)
from core.db_base import BaseModel, enum_values
from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

# Use JSONB on PostgreSQL, fall back to generic JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class AccountType(enum.StrEnum):
    """High-level account classification."""

    CASH = "cash"
    BANK = "bank"
    CREDIT = "credit"
    EWALLET = "ewallet"
    OTHER = "other"


class TransactionType(enum.StrEnum):
    """Transaction classification.

    ``TRANSFER`` moves money between accounts and must NOT be treated as income
    or expense in summaries.
    """

    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"


class Account(BaseModel):
    """A financial account (cash, bank, e-wallet, ...)."""

    __tablename__ = "accounts"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[AccountType] = mapped_column(
        Enum(AccountType, name="account_type", values_callable=enum_values),
        nullable=False,
        default=AccountType.CASH,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="IDR")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    transactions: Mapped[list[Transaction]] = relationship(
        back_populates="account",
        foreign_keys="Transaction.account_id",
    )


class Transaction(BaseModel):
    """A single financial transaction.

    ``amount`` is always stored as a positive magnitude; the sign/meaning is
    derived from ``transaction_type`` in the service/summary layer.
    """

    __tablename__ = "transactions"

    date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    transaction_type: Mapped[TransactionType] = mapped_column(
        Enum(TransactionType, name="transaction_type", values_callable=enum_values),
        nullable=False,
    )

    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # For transfers: the other account involved (destination for the source leg).
    counterparty_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )

    extra_data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    # Optional caller-supplied dedupe key (spec 16). Unique when present, so a
    # retried financial write cannot post the same transaction twice. NULLs stay
    # distinct in a PostgreSQL unique index, so key-less writes never collide.
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)

    account: Mapped[Account] = relationship(
        back_populates="transactions",
        foreign_keys=[account_id],
    )

    __table_args__ = (
        Index("ix_transactions_date", "date"),
        Index("ix_transactions_account_id", "account_id"),
        Index("ix_transactions_category", "category"),
        Index("ix_transactions_type", "transaction_type"),
        Index("uq_transactions_idempotency_key", "idempotency_key", unique=True),
    )
