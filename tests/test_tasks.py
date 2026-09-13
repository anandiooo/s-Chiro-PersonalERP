"""Tests for the Tasks domain (service + agent tools)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from core.audit import AuditLog
from core.enums import Priority
from domains.projects.schemas import ProjectCreate
from domains.projects.service import ProjectService
from domains.tasks.models import TaskStatus
from domains.tasks.schemas import TaskCreate, TaskUpdate
from domains.tasks.service import TaskError, TaskService
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionDenied, PermissionLevel
from agent.tools.tasks.tools import (
    CompleteTaskTool,
    CreateTaskTool,
    DeleteTaskTool,
    GetOverdueTasksTool,
    GetUpcomingTasksTool,
)


async def _audit_actions(session: AsyncSession) -> list[str]:
    result = await session.execute(select(AuditLog.action))
    return list(result.scalars().all())


async def test_create_task_persists_and_audits(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    task = await service.create_task(
        TaskCreate(title="Submit OS assignment", priority=Priority.HIGH)
    )

    assert task.title == "Submit OS assignment"
    assert task.status is TaskStatus.TODO
    assert task.completed_at is None
    assert "tasks.create_task" in await _audit_actions(db_session)


async def test_create_task_with_unknown_project_rejected(
    db_session: AsyncSession,
) -> None:
    import uuid

    service = TaskService(db_session)
    with pytest.raises(TaskError):
        await service.create_task(
            TaskCreate(title="orphan", project_id=uuid.uuid4())
        )


async def test_create_task_links_to_project(db_session: AsyncSession) -> None:
    project = await ProjectService(db_session).create_project(
        ProjectCreate(name="Chiro")
    )
    service = TaskService(db_session)
    task = await service.create_task(
        TaskCreate(title="wire agent", project_id=project.id)
    )
    assert task.project_id == project.id

    assert [t.id for t in await service.list_tasks(project_id=project.id)] == [task.id]


async def test_overdue_and_upcoming_partition(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    today = date.today()
    await service.create_task(
        TaskCreate(title="late", due_date=today - timedelta(days=2))
    )
    await service.create_task(
        TaskCreate(title="soon", due_date=today + timedelta(days=3))
    )
    await service.create_task(
        TaskCreate(title="far", due_date=today + timedelta(days=60))
    )
    await service.create_task(TaskCreate(title="someday"))

    overdue = [t.title for t in await service.get_overdue_tasks(today=today)]
    upcoming = [t.title for t in await service.get_upcoming_tasks(today=today, days=7)]

    assert overdue == ["late"]
    assert upcoming == ["soon"]


async def test_upcoming_respects_window(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    today = date.today()
    await service.create_task(TaskCreate(title="soon", due_date=today + timedelta(days=3)))

    assert await service.get_upcoming_tasks(today=today, days=1) == []
    assert len(await service.get_upcoming_tasks(today=today, days=3)) == 1
    with pytest.raises(TaskError):
        await service.get_upcoming_tasks(today=today, days=-1)


async def test_complete_task_sets_status_and_timestamp(
    db_session: AsyncSession,
) -> None:
    service = TaskService(db_session)
    task = await service.create_task(TaskCreate(title="finish"))

    completed = await service.complete_task(task.id)
    assert completed.status is TaskStatus.DONE
    assert completed.completed_at is not None
    assert "tasks.complete_task" in await _audit_actions(db_session)

    with pytest.raises(TaskError):
        await service.complete_task(task.id)


async def test_cancelled_and_done_tasks_are_not_overdue(
    db_session: AsyncSession,
) -> None:
    service = TaskService(db_session)
    today = date.today()
    first = await service.create_task(
        TaskCreate(title="late", due_date=today - timedelta(days=1))
    )
    second = await service.create_task(
        TaskCreate(title="also late", due_date=today - timedelta(days=1))
    )

    await service.complete_task(first.id)
    await service.cancel_task(second.id)

    assert await service.get_overdue_tasks(today=today) == []


async def test_dependency_blocks_completion_until_done(
    db_session: AsyncSession,
) -> None:
    service = TaskService(db_session)
    prerequisite = await service.create_task(TaskCreate(title="design"))
    dependent = await service.create_task(
        TaskCreate(title="build", depends_on=[prerequisite.id])
    )

    blockers = await service.get_blockers(dependent.id)
    assert [b.id for b in blockers] == [prerequisite.id]

    with pytest.raises(TaskError, match="blocked by"):
        await service.complete_task(dependent.id)

    await service.complete_task(prerequisite.id)
    completed = await service.complete_task(dependent.id)
    assert completed.status is TaskStatus.DONE


async def test_dependency_cycle_rejected(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    first = await service.create_task(TaskCreate(title="a"))
    second = await service.create_task(TaskCreate(title="b", depends_on=[first.id]))

    with pytest.raises(TaskError, match="cycle"):
        await service.add_dependency(first.id, second.id)


async def test_self_dependency_rejected(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    task = await service.create_task(TaskCreate(title="a"))
    with pytest.raises(TaskError, match="itself"):
        await service.add_dependency(task.id, task.id)


async def test_duplicate_dependency_rejected(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    first = await service.create_task(TaskCreate(title="a"))
    second = await service.create_task(TaskCreate(title="b"))
    await service.add_dependency(second.id, first.id)
    with pytest.raises(TaskError, match="already recorded"):
        await service.add_dependency(second.id, first.id)


async def test_update_task_changes_fields(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    task = await service.create_task(TaskCreate(title="draft"))

    updated = await service.update_task(
        task.id, TaskUpdate(title="final", priority=Priority.CRITICAL, tags=["os"])
    )
    assert updated.title == "final"
    assert updated.priority is Priority.CRITICAL
    assert updated.tags == ["os"]

    with pytest.raises(TaskError):
        await service.update_task(task.id, TaskUpdate())


async def test_delete_task_removes_row(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    task = await service.create_task(TaskCreate(title="throwaway"))

    result = await service.delete_task(task.id)
    assert result["title"] == "throwaway"
    assert await service.list_tasks() == []
    assert "tasks.delete_task" in await _audit_actions(db_session)


async def test_task_summary_counts(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    today = date.today()
    await service.create_task(TaskCreate(title="late", due_date=today - timedelta(days=1)))
    await service.create_task(TaskCreate(title="today", due_date=today))
    done = await service.create_task(TaskCreate(title="done"))
    await service.complete_task(done.id)

    summary = await service.get_summary(today=today)
    assert summary.by_status[TaskStatus.DONE.value] == 1
    assert summary.overdue == 1
    assert summary.due_today == 1
    assert summary.total_open == 2


# ---- Agent tools ----
async def test_create_task_tool_requires_approval(db_session: AsyncSession) -> None:
    tool = CreateTaskTool(db_session)
    with pytest.raises(PermissionDenied):
        await tool.run({"title": "x"}, granted=PermissionLevel.EXECUTE, approved=False)


async def test_create_task_tool_succeeds_with_approval(
    db_session: AsyncSession,
) -> None:
    tool = CreateTaskTool(db_session)
    result = await tool.run(
        {"title": "Submit OS assignment", "due_date": "2026-09-14", "priority": "high"},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert result["success"] is True
    assert result["status"] == "todo"
    assert result["due_date"] == "2026-09-14"


async def test_upcoming_and_overdue_tools_are_reads(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    today = date.today()
    await service.create_task(TaskCreate(title="late", due_date=today - timedelta(days=1)))
    await service.create_task(TaskCreate(title="soon", due_date=today + timedelta(days=1)))

    overdue = await GetOverdueTasksTool(db_session).run(
        {}, granted=PermissionLevel.READ
    )
    upcoming = await GetUpcomingTasksTool(db_session).run(
        {"days": 7}, granted=PermissionLevel.READ
    )

    assert [t["title"] for t in overdue["tasks"]] == ["late"]
    assert [t["title"] for t in upcoming["tasks"]] == ["soon"]


async def test_complete_task_tool_respects_blockers(db_session: AsyncSession) -> None:
    service = TaskService(db_session)
    prerequisite = await service.create_task(TaskCreate(title="design"))
    dependent = await service.create_task(
        TaskCreate(title="build", depends_on=[prerequisite.id])
    )

    tool = CompleteTaskTool(db_session)
    with pytest.raises(TaskError, match="blocked by"):
        await tool.run(
            {"task_id": str(dependent.id)},
            granted=PermissionLevel.EXECUTE,
            approved=True,
        )

    forced = await tool.run(
        {"task_id": str(dependent.id), "force": True},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert forced["status"] == "done"


async def test_delete_task_tool_requires_highest_permission(
    db_session: AsyncSession,
) -> None:
    service = TaskService(db_session)
    task = await service.create_task(TaskCreate(title="throwaway"))
    tool = DeleteTaskTool(db_session)

    # EXECUTE is not enough for a destructive action.
    with pytest.raises(PermissionDenied):
        await tool.run(
            {"task_id": str(task.id)},
            granted=PermissionLevel.EXECUTE,
            approved=True,
        )

    # AUTONOMOUS still requires explicit approval.
    with pytest.raises(PermissionDenied):
        await tool.run(
            {"task_id": str(task.id)},
            granted=PermissionLevel.AUTONOMOUS,
            approved=False,
        )

    result = await tool.run(
        {"task_id": str(task.id)},
        granted=PermissionLevel.AUTONOMOUS,
        approved=True,
    )
    assert result["success"] is True
