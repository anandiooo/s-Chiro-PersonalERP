"""Task repository (Phase 1).

Overdue/upcoming/dependency queries are expressed in SQL so the agent gets
compact, already-filtered results instead of raw tables (spec section 9).

Spec reference: sections 6, 9, 18.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from core.enums import Priority, priority_weight
from core.repository import BaseRepository
from sqlalchemy import Select, case, func, select
from sqlalchemy.sql.elements import ColumnElement

from domains.tasks.models import OPEN_TASK_STATUSES, Task, TaskDependency, TaskStatus

_PRIORITY_ORDER: dict[Priority, int] = {p: priority_weight(p) for p in Priority}


def _importance_order() -> ColumnElement[int]:
    """Deterministic priority ordering computed in SQL (spec RULE 5)."""
    return case(_PRIORITY_ORDER, value=Task.priority, else_=0)


class TaskRepository(BaseRepository[Task]):
    """Queries for tasks and their dependencies."""

    model = Task

    def _base_list_query(self) -> Select[tuple[Task]]:
        """Shared ordering used by the list-style queries.

        Ordering: most important first, then soonest due, then oldest created.
        Rows without a due date sort last among equal priorities.
        """
        return select(Task).order_by(
            _importance_order().desc(),
            Task.due_date.is_(None),
            Task.due_date.asc(),
            Task.created_at.asc(),
        )

    async def list_filtered(
        self,
        *,
        status: TaskStatus | None = None,
        project_id: uuid.UUID | None = None,
        open_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Task]:
        stmt = self._base_list_query()
        if status is not None:
            stmt = stmt.where(Task.status == status)
        elif open_only:
            stmt = stmt.where(Task.status.in_(OPEN_TASK_STATUSES))
        if project_id is not None:
            stmt = stmt.where(Task.project_id == project_id)
        stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_overdue(self, *, today: date, limit: int = 100) -> list[Task]:
        """Open tasks whose due date is strictly before ``today``."""
        result = await self.session.execute(
            self._base_list_query()
            .where(
                Task.due_date.is_not(None),
                Task.due_date < today,
                Task.status.in_(OPEN_TASK_STATUSES),
            )
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_upcoming(
        self, *, today: date, days: int = 7, limit: int = 100
    ) -> list[Task]:
        """Open tasks due between ``today`` and ``today + days`` (inclusive)."""
        end = today + timedelta(days=days)
        result = await self.session.execute(
            self._base_list_query()
            .where(
                Task.due_date.is_not(None),
                Task.due_date >= today,
                Task.due_date <= end,
                Task.status.in_(OPEN_TASK_STATUSES),
            )
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_by_status(self) -> dict[str, int]:
        result = await self.session.execute(
            select(Task.status, func.count()).group_by(Task.status)
        )
        return {status.value: count for status, count in result.all()}

    async def count_overdue(self, *, today: date) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Task)
            .where(
                Task.due_date.is_not(None),
                Task.due_date < today,
                Task.status.in_(OPEN_TASK_STATUSES),
            )
        )
        return int(result.scalar_one())

    async def count_due_on(self, *, day: date) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Task)
            .where(Task.due_date == day, Task.status.in_(OPEN_TASK_STATUSES))
        )
        return int(result.scalar_one())

    # ---- Dependencies ----
    async def add_dependency(
        self, task_id: uuid.UUID, depends_on_id: uuid.UUID
    ) -> TaskDependency:
        dependency = TaskDependency(task_id=task_id, depends_on_id=depends_on_id)
        self.session.add(dependency)
        await self.session.flush()
        return dependency

    async def list_dependency_ids(self, task_id: uuid.UUID) -> list[uuid.UUID]:
        """Return the ids of the tasks that ``task_id`` depends on."""
        result = await self.session.execute(
            select(TaskDependency.depends_on_id).where(TaskDependency.task_id == task_id)
        )
        return list(result.scalars().all())

    async def list_incomplete_dependencies(self, task_id: uuid.UUID) -> list[Task]:
        """Return dependencies of ``task_id`` that are not yet done."""
        result = await self.session.execute(
            select(Task)
            .join(TaskDependency, TaskDependency.depends_on_id == Task.id)
            .where(TaskDependency.task_id == task_id, Task.status != TaskStatus.DONE)
        )
        return list(result.scalars().all())
