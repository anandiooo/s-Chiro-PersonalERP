"""Task Pydantic schemas (Phase 1).

Spec reference: sections 7.3, 17.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from datetime import datetime

from core.enums import Priority
from core.schemas import BaseSchema
from pydantic import Field

from domains.tasks.models import TaskStatus

MAX_TAGS = 20


class TaskCreate(BaseSchema):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    priority: Priority = Priority.MEDIUM
    due_date: date_type | None = None
    estimated_minutes: int | None = Field(default=None, gt=0, le=60 * 24 * 365)
    project_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)
    depends_on: list[uuid.UUID] = Field(default_factory=list)


class TaskUpdate(BaseSchema):
    """Partial update -- only the supplied fields are changed.

    ``status`` is intentionally absent: use the dedicated complete/cancel
    endpoints so status transitions stay auditable and verified.
    """

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    priority: Priority | None = None
    due_date: date_type | None = None
    estimated_minutes: int | None = Field(default=None, gt=0, le=60 * 24 * 365)
    project_id: uuid.UUID | None = None
    tags: list[str] | None = Field(default=None, max_length=MAX_TAGS)


class TaskRead(BaseSchema):
    id: uuid.UUID
    title: str
    description: str | None
    status: TaskStatus
    priority: Priority
    due_date: date_type | None
    estimated_minutes: int | None
    project_id: uuid.UUID | None
    tags: list[str]
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TaskSummary(BaseSchema):
    """Compact deterministic roll-up for dashboards and the agent (spec 9)."""

    total_open: int
    by_status: dict[str, int]
    overdue: int
    due_today: int
