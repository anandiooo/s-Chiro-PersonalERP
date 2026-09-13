"""Declarative base and common column mixins (Phase 0).

Every entity gets a UUID primary key and ``created_at`` / ``updated_at``
timestamps. Using SQLAlchemy 2.0 typed ``Mapped`` / ``mapped_column``.

Spec reference: section 18.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import Uuid


def enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    """``values_callable`` for SQLAlchemy ``Enum`` columns.

    By default SQLAlchemy persists enum member *names* (e.g. ``"CASH"``) while
    the migrations declare PostgreSQL enum types using member *values*
    (e.g. ``"cash"``). Passing this function keeps the ORM and the database in
    agreement so writes work against a real PostgreSQL server.

    Usage::

        Enum(AccountType, name="account_type", values_callable=enum_values)
    """
    return [str(member.value) for member in enum_cls]


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class UUIDPrimaryKeyMixin:
    """Adds a UUID primary key generated application-side."""

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )


class TimestampMixin:
    """Adds server-managed ``created_at`` / ``updated_at`` columns."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class BaseModel(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Abstract convenience base combining UUID PK + timestamps."""

    __abstract__ = True
