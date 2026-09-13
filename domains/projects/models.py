"""Project ORM models (Phase 1).

Projects group work into deliverables with milestones, a status, a priority and
a 0-100 progress figure. ``Milestone`` records the checkpoints that drive
progress.

Spec reference: sections 7.2, 18.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime

from core.db_base import BaseModel, enum_values
from core.enums import Priority
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

# JSONB on PostgreSQL, generic JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class ProjectStatus(enum.StrEnum):
    """Lifecycle state of a project."""

    PLANNING = "planning"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    ARCHIVED = "archived"


# Statuses that are considered "open" work (used by list filters and summaries).
OPEN_PROJECT_STATUSES = (
    ProjectStatus.PLANNING,
    ProjectStatus.ACTIVE,
    ProjectStatus.PAUSED,
)


class Project(BaseModel):
    """A trackable body of work with milestones and a deadline."""

    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ProjectStatus] = mapped_column(
        Enum(ProjectStatus, name="project_status", values_callable=enum_values),
        nullable=False,
        default=ProjectStatus.PLANNING,
    )
    priority: Mapped[Priority] = mapped_column(
        Enum(Priority, name="priority", values_callable=enum_values),
        nullable=False,
        default=Priority.MEDIUM,
    )
    progress: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    extra_data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    milestones: Mapped[list[Milestone]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="Milestone.position",
    )

    __table_args__ = (
        CheckConstraint(
            "progress >= 0 AND progress <= 100", name="ck_projects_progress_range"
        ),
        Index("ix_projects_status", "status"),
        Index("ix_projects_priority", "priority"),
        Index("ix_projects_due_date", "due_date"),
    )


class Milestone(BaseModel):
    """A checkpoint inside a project."""

    __tablename__ = "milestones"

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    project: Mapped[Project] = relationship(back_populates="milestones")

    __table_args__ = (Index("ix_milestones_project_id", "project_id"),)
