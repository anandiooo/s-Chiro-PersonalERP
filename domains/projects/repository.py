"""Project repository (Phase 1).

All project/milestone data access. Ordering and counting are done in SQL so the
agent never receives more rows than it needs (spec section 9).

Spec reference: sections 6, 9, 18.
"""

from __future__ import annotations

import uuid
from datetime import date

from core.enums import Priority, priority_weight
from core.repository import BaseRepository
from sqlalchemy import case, func, select

from domains.projects.models import Milestone, Project, ProjectStatus

# Deterministic priority ordering computed in SQL (never left to the LLM).
_PRIORITY_ORDER: dict[Priority, int] = {p: priority_weight(p) for p in Priority}


class ProjectRepository(BaseRepository[Project]):
    """Queries for projects."""

    model = Project

    async def list_filtered(
        self,
        *,
        status: ProjectStatus | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Project]:
        """Return projects, most important (priority) then soonest due first.

        Archived projects are excluded unless explicitly requested.
        """
        stmt = select(Project)
        if status is not None:
            stmt = stmt.where(Project.status == status)
        else:
            stmt = stmt.where(Project.status != ProjectStatus.ARCHIVED)
        stmt = (
            stmt.order_by(
                case(_PRIORITY_ORDER, value=Project.priority, else_=0).desc(),
                Project.due_date.is_(None),
                Project.due_date.asc(),
                Project.created_at.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_by_status(self) -> dict[str, int]:
        """Return a status -> count mapping (SQL aggregation, spec 9)."""
        result = await self.session.execute(
            select(Project.status, func.count()).group_by(Project.status)
        )
        return {status.value: count for status, count in result.all()}

    async def count_overdue(self, *, today: date) -> int:
        """Count open projects whose due date has passed."""
        result = await self.session.execute(
            select(func.count())
            .select_from(Project)
            .where(
                Project.due_date.is_not(None),
                Project.due_date < today,
                Project.status.in_(
                    (
                        ProjectStatus.PLANNING,
                        ProjectStatus.ACTIVE,
                        ProjectStatus.PAUSED,
                    )
                ),
            )
        )
        return int(result.scalar_one())


class MilestoneRepository(BaseRepository[Milestone]):
    """Queries for milestones."""

    model = Milestone

    async def list_by_project(self, project_id: uuid.UUID) -> list[Milestone]:
        """Return a project's milestones in display order."""
        result = await self.session.execute(
            select(Milestone)
            .where(Milestone.project_id == project_id)
            .order_by(Milestone.position.asc(), Milestone.created_at.asc())
        )
        return list(result.scalars().all())

    async def completion_counts(self, project_id: uuid.UUID) -> tuple[int, int]:
        """Return ``(total, completed)`` milestone counts for a project."""
        result = await self.session.execute(
            select(
                func.count(),
                func.count(Milestone.completed_at),
            ).where(Milestone.project_id == project_id)
        )
        total, completed = result.one()
        return int(total), int(completed)
