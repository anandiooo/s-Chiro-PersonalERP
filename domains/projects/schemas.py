"""Project Pydantic schemas (Phase 1).

The API/tool contract. ORM models stay internal; routers and tools speak these
schemas only.

Spec reference: sections 7.2, 17.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from datetime import datetime

from core.enums import Priority
from core.schemas import BaseSchema
from pydantic import Field

from domains.projects.models import ProjectStatus


# ---- Projects ----
class ProjectCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = None
    priority: Priority = Priority.MEDIUM
    start_date: date_type | None = None
    due_date: date_type | None = None


class ProjectUpdate(BaseSchema):
    """Partial update -- only the supplied fields are changed."""

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    status: ProjectStatus | None = None
    priority: Priority | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    start_date: date_type | None = None
    due_date: date_type | None = None


class ProjectRead(BaseSchema):
    id: uuid.UUID
    name: str
    description: str | None
    status: ProjectStatus
    priority: Priority
    progress: int
    start_date: date_type | None
    due_date: date_type | None
    created_at: datetime
    updated_at: datetime


# ---- Milestones ----
class MilestoneCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=160)
    due_date: date_type | None = None
    position: int = Field(default=0, ge=0)


class MilestoneRead(BaseSchema):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    due_date: date_type | None
    completed_at: datetime | None
    position: int


class ProjectSummary(BaseSchema):
    """Compact, deterministic roll-up for dashboards and the agent (spec 9)."""

    total_projects: int
    by_status: dict[str, int]
    overdue_projects: int
