"""Task service -- business logic (Phase 1).

Mirrors the finance/projects slices: all rules live here, every state-changing
action is audited (spec 14) and verified by re-reading the persisted row and
comparing it against what was intended (spec 15).

Dependency rules are enforced deterministically in code -- the LLM never decides
whether a task is blocked (spec RULES 5, 24).

Spec reference: sections 7.3, 9, 14, 15.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from core.audit import write_audit
from sqlalchemy.ext.asyncio import AsyncSession

from domains.projects.models import Project
from domains.projects.repository import ProjectRepository
from domains.tasks.models import Task, TaskStatus
from domains.tasks.repository import TaskRepository
from domains.tasks.schemas import TaskCreate, TaskSummary, TaskUpdate

_TASK_FIELDS = (
    "title",
    "description",
    "priority",
    "due_date",
    "estimated_minutes",
    "project_id",
    "tags",
)


def _norm(value: Any) -> Any:
    """Normalize a value for comparison (enums -> their stored value)."""
    return value.value if hasattr(value, "value") else value


class TaskError(Exception):
    """Domain error for invalid task operations."""


class TaskService:
    """Coordinates task repositories, dependency rules, audit and verification."""

    def __init__(self, session: AsyncSession, *, source: str = "api") -> None:
        self.session = session
        self.source = source
        self.tasks = TaskRepository(session)
        # Used only to validate the project a task is filed under.
        self.projects = ProjectRepository(session)

    # ---- Reads ----
    async def get_task(self, task_id: uuid.UUID) -> Task:
        task = await self.tasks.get(task_id)
        if task is None:
            raise TaskError(f"task not found: {task_id}")
        return task

    async def list_tasks(
        self,
        *,
        status: TaskStatus | None = None,
        project_id: uuid.UUID | None = None,
        open_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Task]:
        return await self.tasks.list_filtered(
            status=status,
            project_id=project_id,
            open_only=open_only,
            limit=limit,
            offset=offset,
        )

    async def get_overdue_tasks(
        self, *, today: date | None = None, limit: int = 100
    ) -> list[Task]:
        return await self.tasks.list_overdue(today=today or date.today(), limit=limit)

    async def get_upcoming_tasks(
        self, *, days: int = 7, today: date | None = None, limit: int = 100
    ) -> list[Task]:
        if days < 0:
            raise TaskError("days must not be negative")
        return await self.tasks.list_upcoming(
            today=today or date.today(), days=days, limit=limit
        )

    async def get_summary(self, *, today: date | None = None) -> TaskSummary:
        """Deterministic roll-up computed in SQL (spec 9)."""
        today = today or date.today()
        by_status = await self.tasks.count_by_status()
        open_total = sum(
            count
            for status_value, count in by_status.items()
            if status_value != TaskStatus.DONE.value
            and status_value != TaskStatus.CANCELLED.value
        )
        return TaskSummary(
            total_open=open_total,
            by_status=by_status,
            overdue=await self.tasks.count_overdue(today=today),
            due_today=await self.tasks.count_due_on(day=today),
        )

    async def get_blockers(self, task_id: uuid.UUID) -> list[Task]:
        """Return the unfinished tasks blocking ``task_id``."""
        await self.get_task(task_id)
        return await self.tasks.list_incomplete_dependencies(task_id)

    # ---- Writes ----
    async def create_task(self, data: TaskCreate) -> Task:
        if data.project_id is not None:
            project: Project | None = await self.projects.get(data.project_id)
            if project is None:
                raise TaskError(f"project not found: {data.project_id}")

        task = Task(
            title=data.title,
            description=data.description,
            status=TaskStatus.TODO,
            priority=data.priority,
            due_date=data.due_date,
            estimated_minutes=data.estimated_minutes,
            project_id=data.project_id,
            tags=list(data.tags),
            extra_data={},
            completed_at=None,
        )
        await self.tasks.add(task)

        for dependency_id in data.depends_on:
            await self._link_dependency(task.id, dependency_id)

        return await self._verify_and_audit(
            task,
            action="tasks.create_task",
            arguments=data.model_dump(mode="json"),
            expected={
                "title": data.title,
                "status": TaskStatus.TODO,
                "priority": data.priority,
                "due_date": data.due_date,
                "project_id": data.project_id,
            },
            changed={"title": data.title, "priority": _norm(data.priority)},
        )

    async def update_task(self, task_id: uuid.UUID, data: TaskUpdate) -> Task:
        """Apply a partial update.

        Note: an explicit ``None`` means "not supplied", so nullable fields
        cannot be cleared here.
        """
        task = await self.get_task(task_id)
        if data.project_id is not None and await self.projects.get(data.project_id) is None:
            raise TaskError(f"project not found: {data.project_id}")
        changed = self._apply_update(task, data)
        if not changed:
            raise TaskError("no updatable fields supplied")
        await self.session.flush()
        return await self._verify_and_audit(
            task,
            action="tasks.update_task",
            arguments={"task_id": str(task_id), **data.model_dump(mode="json")},
            expected={field: getattr(task, field) for field in changed},
            changed=changed,
        )

    async def complete_task(self, task_id: uuid.UUID, *, force: bool = False) -> Task:
        """Mark a task done.

        Refuses while unfinished dependencies remain, unless ``force=True`` --
        a deterministic dependency check, not an LLM judgement (spec RULE 5).
        """
        task = await self.get_task(task_id)
        if task.status is TaskStatus.DONE:
            raise TaskError("task is already completed")
        if not force:
            blockers = await self.tasks.list_incomplete_dependencies(task_id)
            if blockers:
                titles = ", ".join(b.title for b in blockers[:5])
                raise TaskError(
                    f"task is blocked by {len(blockers)} unfinished "
                    f"dependenc{'y' if len(blockers) == 1 else 'ies'}: {titles}"
                )
        task.status = TaskStatus.DONE
        task.completed_at = datetime.now(UTC)
        await self.session.flush()
        return await self._verify_and_audit(
            task,
            action="tasks.complete_task",
            arguments={"task_id": str(task_id), "forced": force},
            expected={"status": TaskStatus.DONE},
            changed={"status": TaskStatus.DONE.value},
        )

    async def cancel_task(self, task_id: uuid.UUID) -> Task:
        task = await self.get_task(task_id)
        if task.status is TaskStatus.CANCELLED:
            raise TaskError("task is already cancelled")
        task.status = TaskStatus.CANCELLED
        await self.session.flush()
        return await self._verify_and_audit(
            task,
            action="tasks.cancel_task",
            arguments={"task_id": str(task_id)},
            expected={"status": TaskStatus.CANCELLED},
            changed={"status": TaskStatus.CANCELLED.value},
        )

    async def delete_task(self, task_id: uuid.UUID) -> dict[str, str]:
        """Hard-delete a task. Destructive -> high-risk permission at tool level."""
        task = await self.get_task(task_id)
        title = task.title
        await self.session.delete(task)
        await self.session.flush()
        if await self.tasks.exists(task_id):
            await write_audit(
                self.session,
                action="tasks.delete_task",
                source=self.source,
                entity_type="task",
                entity_id=task_id,
                arguments={"task_id": str(task_id)},
                result={"error": "verification_failed"},
                success=False,
            )
            raise TaskError("task deletion verification failed: row still present")
        await write_audit(
            self.session,
            action="tasks.delete_task",
            source=self.source,
            entity_type="task",
            entity_id=task_id,
            arguments={"task_id": str(task_id)},
            result={"deleted": True, "title": title},
        )
        return {"task_id": str(task_id), "title": title}

    async def add_dependency(
        self, task_id: uuid.UUID, depends_on_id: uuid.UUID
    ) -> list[uuid.UUID]:
        """Record that ``task_id`` depends on ``depends_on_id``."""
        await self._link_dependency(task_id, depends_on_id)
        dependency_ids = await self.tasks.list_dependency_ids(task_id)
        await write_audit(
            self.session,
            action="tasks.add_dependency",
            source=self.source,
            entity_type="task",
            entity_id=task_id,
            arguments={
                "task_id": str(task_id),
                "depends_on_id": str(depends_on_id),
            },
            result={"dependencies": [str(d) for d in dependency_ids]},
        )
        return dependency_ids

    # ---- Internals ----
    async def _link_dependency(
        self, task_id: uuid.UUID, depends_on_id: uuid.UUID
    ) -> None:
        """Validate and persist one dependency edge."""
        if task_id == depends_on_id:
            raise TaskError("a task cannot depend on itself")
        if await self.tasks.get(depends_on_id) is None:
            raise TaskError(f"dependency task not found: {depends_on_id}")
        existing = await self.tasks.list_dependency_ids(task_id)
        if depends_on_id in existing:
            raise TaskError("dependency already recorded")
        if await self._would_create_cycle(task_id, depends_on_id):
            raise TaskError("dependency would create a cycle")
        await self.tasks.add_dependency(task_id, depends_on_id)

    async def _would_create_cycle(
        self, task_id: uuid.UUID, depends_on_id: uuid.UUID
    ) -> bool:
        """Walk the dependency graph up from ``depends_on_id``.

        If ``task_id`` is reachable, adding this edge would create a cycle.
        Bounded by the number of tasks; deterministic, no LLM involved.
        """
        seen: set[uuid.UUID] = set()
        frontier: list[uuid.UUID] = [depends_on_id]
        while frontier:
            current = frontier.pop()
            if current == task_id:
                return True
            if current in seen:
                continue
            seen.add(current)
            frontier.extend(await self.tasks.list_dependency_ids(current))
        return False

    def _apply_update(self, task: Task, data: TaskUpdate) -> dict[str, object]:
        """Apply supplied fields, returning a compact change summary."""
        changed: dict[str, object] = {}
        for field in _TASK_FIELDS:
            value = getattr(data, field)
            if value is None or getattr(task, field) == value:
                continue
            setattr(task, field, value)
            changed[field] = _norm(value)
        return changed

    async def _verify_and_audit(
        self,
        task: Task,
        *,
        action: str,
        arguments: dict[str, Any],
        expected: dict[str, Any],
        changed: dict[str, Any],
    ) -> Task:
        """Re-read the row from the DB, compare to intent, then audit.

        A mismatch means the write did not land as intended: audit the failure
        and raise, so the caller never reports false success (spec 15).
        """
        await self.session.refresh(task)
        actual = {field: _norm(getattr(task, field)) for field in expected}
        wanted = {field: _norm(value) for field, value in expected.items()}
        if actual != wanted:
            await write_audit(
                self.session,
                action=action,
                source=self.source,
                entity_type="task",
                entity_id=task.id,
                arguments=arguments,
                result={
                    "error": "verification_failed",
                    "expected": {k: str(v) for k, v in wanted.items()},
                    "actual": {k: str(v) for k, v in actual.items()},
                },
                success=False,
            )
            raise TaskError(
                f"task verification failed after write: expected {wanted}, found {actual}"
            )
        await write_audit(
            self.session,
            action=action,
            source=self.source,
            entity_type="task",
            entity_id=task.id,
            arguments=arguments,
            result={
                "task_id": str(task.id),
                "changed": changed,
                "status": task.status.value,
            },
        )
        return task
