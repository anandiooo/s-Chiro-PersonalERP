"""Audit trail -- cross-cutting (spec section 14).

Every important state-changing action is recorded so that "what did Chiro do,
when, why, which tool, what changed?" can be answered. The audit table is
deliberately domain-neutral: all domains write to the same table through
``write_audit``.

Secrets must never be written here. The current correlation ID is attached
automatically so an audit row can be traced back to the originating request.

Spec reference: sections 14, 26, 36 (RULE 8).
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, Index, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from core.db_base import BaseModel
from core.logging import get_correlation_id

# JSONB on PostgreSQL, generic JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


def json_safe(value: Any) -> Any:
    """Coerce a value into something ``json.dumps`` can handle.

    Audit payloads are assembled by domain services from whatever they happen to
    be holding -- a ``Decimal`` amount, a ``date``, an enum member, a UUID. The
    audit column is JSON, so those have to be normalized, and doing it HERE means
    no caller has to remember. Money becomes a string rather than a float, so the
    audit trail never loses precision.
    """
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [json_safe(item) for item in value]
    # Anything else (a model, a custom object) is stringified rather than dropped:
    # an audit entry that omits what happened is worse than an ugly one.
    return str(value)


class AuditLog(BaseModel):
    """Immutable audit record for a state-changing action.

    ``arguments`` and ``result`` are compact JSON blobs -- never full payloads
    or secrets.
    """

    __tablename__ = "audit_logs"

    action: Mapped[str] = mapped_column(String(120), nullable=False)
    source: Mapped[str] = mapped_column(String(120), nullable=False, default="api")
    entity_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    arguments: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    result: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_audit_logs_action", "action"),
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
    )


async def write_audit(
    session: AsyncSession,
    *,
    action: str,
    source: str = "api",
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    arguments: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    success: bool = True,
) -> AuditLog:
    """Persist an audit record within the caller's transaction.

    The caller owns the transaction: the row is flushed (so it is visible to
    subsequent queries in the same session) but not committed here. Payloads are
    normalized through :func:`json_safe`, so callers may pass ``Decimal``,
    ``date``, enum and UUID values directly.
    """
    entry = AuditLog(
        action=action,
        source=source,
        entity_type=entity_type,
        entity_id=entity_id,
        arguments=json_safe(arguments or {}),
        result=json_safe(result or {}),
        success=success,
        correlation_id=get_correlation_id(),
    )
    session.add(entry)
    await session.flush()
    return entry
