"""Task agent tools (Phase 1).

Concrete ``Tool`` subclasses that call ``TaskService`` -- never repositories or
SQL (spec RULES 2, 6). Deletion is destructive and therefore mapped to
``AUTONOMOUS``, the highest permission level (spec 13, HIGH-RISK).

Spec reference: sections 7.3, 12, 13.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from typing import Any

from core.enums import Priority
from domains.tasks.models import TaskStatus
from domains.tasks.schemas import TaskCreate, TaskUpdate
from domains.tasks.service import TaskService
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.base import Tool
from agent.tools.serializers import task_dict


class CreateTaskArgs(BaseModel):
    """Input schema for tasks.create_task."""

    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    priority: Priority = Priority.MEDIUM
    due_date: date_type | None = None
    estimated_minutes: int | None = Field(default=None, gt=0)
    project_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list)
    depends_on: list[uuid.UUID] = Field(default_factory=list)


class CreateTaskTool(Tool[CreateTaskArgs]):
    name = "tasks.create_task"
    description = (
        "Create a task with a title, optional due date, estimate, project, tags "
        "and dependencies. Only create tasks the user actually asked for."
    )
    input_model = CreateTaskArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = TaskService(session, source=source)

    async def _run(self, args: CreateTaskArgs) -> dict[str, Any]:
        task = await self._service.create_task(
            TaskCreate(
                title=args.title,
                description=args.description,
                priority=args.priority,
                due_date=args.due_date,
                estimated_minutes=args.estimated_minutes,
                project_id=args.project_id,
                tags=args.tags,
                depends_on=args.depends_on,
            )
        )
        return {"success": True, **task_dict(task)}


class ListTasksArgs(BaseModel):
    """Input schema for tasks.list_tasks."""

    status: TaskStatus | None = None
    project_id: uuid.UUID | None = None
    open_only: bool = True
    limit: int = Field(default=20, ge=1, le=100)


class ListTasksTool(Tool[ListTasksArgs]):
    name = "tasks.list_tasks"
    description = (
        "List tasks, most important and soonest-due first. By default only "
        "unfinished tasks are returned."
    )
    input_model = ListTasksArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = TaskService(session, source=source)

    async def _run(self, args: ListTasksArgs) -> dict[str, Any]:
        tasks = await self._service.list_tasks(
            status=args.status,
            project_id=args.project_id,
            open_only=args.open_only and args.status is None,
            limit=args.limit,
        )
        return {
            "success": True,
            "count": len(tasks),
            "tasks": [task_dict(t) for t in tasks],
        }


class UpdateTaskArgs(BaseModel):
    """Input schema for tasks.update_task (partial update)."""

    task_id: uuid.UUID
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    priority: Priority | None = None
    due_date: date_type | None = None
    estimated_minutes: int | None = Field(default=None, gt=0)
    project_id: uuid.UUID | None = None
    tags: list[str] | None = None


class UpdateTaskTool(Tool[UpdateTaskArgs]):
    name = "tasks.update_task"
    description = "Update a task's title, priority, due date, estimate, project or tags."
    input_model = UpdateTaskArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = TaskService(session, source=source)

    async def _run(self, args: UpdateTaskArgs) -> dict[str, Any]:
        task = await self._service.update_task(
            args.task_id,
            TaskUpdate(
                title=args.title,
                description=args.description,
                priority=args.priority,
                due_date=args.due_date,
                estimated_minutes=args.estimated_minutes,
                project_id=args.project_id,
                tags=args.tags,
            ),
        )
        return {"success": True, **task_dict(task)}


class CompleteTaskArgs(BaseModel):
    """Input schema for tasks.complete_task."""

    task_id: uuid.UUID
    force: bool = Field(
        default=False,
        description="Complete even if unfinished dependencies remain.",
    )


class CompleteTaskTool(Tool[CompleteTaskArgs]):
    name = "tasks.complete_task"
    description = (
        "Mark a task as done. Fails if the task still has unfinished "
        "dependencies; set force=true only after the user confirms."
    )
    input_model = CompleteTaskArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = TaskService(session, source=source)

    async def _run(self, args: CompleteTaskArgs) -> dict[str, Any]:
        task = await self._service.complete_task(args.task_id, force=args.force)
        return {"success": True, **task_dict(task)}


class DeleteTaskArgs(BaseModel):
    """Input schema for tasks.delete_task."""

    task_id: uuid.UUID


class DeleteTaskTool(Tool[DeleteTaskArgs]):
    name = "tasks.delete_task"
    description = (
        "Permanently delete a task. Destructive and irreversible -- requires "
        "explicit user confirmation and the highest permission level."
    )
    input_model = DeleteTaskArgs
    permission_level = PermissionLevel.AUTONOMOUS

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = TaskService(session, source=source)

    async def _run(self, args: DeleteTaskArgs) -> dict[str, Any]:
        result = await self._service.delete_task(args.task_id)
        return {"success": True, **result}


class GetOverdueTasksArgs(BaseModel):
    """Input schema for tasks.get_overdue_tasks."""

    limit: int = Field(default=20, ge=1, le=100)


class GetOverdueTasksTool(Tool[GetOverdueTasksArgs]):
    name = "tasks.get_overdue_tasks"
    description = "List unfinished tasks whose due date has already passed."
    input_model = GetOverdueTasksArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = TaskService(session, source=source)

    async def _run(self, args: GetOverdueTasksArgs) -> dict[str, Any]:
        tasks = await self._service.get_overdue_tasks(limit=args.limit)
        return {
            "success": True,
            "count": len(tasks),
            "tasks": [task_dict(t) for t in tasks],
        }


class GetUpcomingTasksArgs(BaseModel):
    """Input schema for tasks.get_upcoming_tasks."""

    days: int = Field(default=7, ge=0, le=365)
    limit: int = Field(default=20, ge=1, le=100)


class GetUpcomingTasksTool(Tool[GetUpcomingTasksArgs]):
    name = "tasks.get_upcoming_tasks"
    description = "List unfinished tasks due within the next N days (default 7)."
    input_model = GetUpcomingTasksArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = TaskService(session, source=source)

    async def _run(self, args: GetUpcomingTasksArgs) -> dict[str, Any]:
        tasks = await self._service.get_upcoming_tasks(days=args.days, limit=args.limit)
        return {
            "success": True,
            "count": len(tasks),
            "days": args.days,
            "tasks": [task_dict(t) for t in tasks],
        }
