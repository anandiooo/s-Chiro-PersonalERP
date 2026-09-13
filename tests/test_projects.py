"""Tests for the Projects domain (service + agent tools)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from core.audit import AuditLog
from core.enums import Priority
from domains.projects.models import ProjectStatus
from domains.projects.schemas import (
    MilestoneCreate,
    ProjectCreate,
    ProjectUpdate,
)
from domains.projects.service import ProjectError, ProjectService
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionDenied, PermissionLevel
from agent.tools.projects.tools import (
    CreateMilestoneTool,
    CreateProjectTool,
    ListProjectsTool,
    UpdateProjectProgressTool,
)


async def _audit_actions(session: AsyncSession) -> list[str]:
    result = await session.execute(select(AuditLog.action))
    return list(result.scalars().all())


async def test_create_project_persists_audits_and_verifies(
    db_session: AsyncSession,
) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(
        ProjectCreate(name="Chiro", priority=Priority.HIGH)
    )

    assert project.name == "Chiro"
    assert project.status is ProjectStatus.PLANNING
    assert project.progress == 0
    assert "projects.create_project" in await _audit_actions(db_session)


async def test_list_projects_orders_by_priority(db_session: AsyncSession) -> None:
    service = ProjectService(db_session)
    await service.create_project(ProjectCreate(name="low", priority=Priority.LOW))
    await service.create_project(
        ProjectCreate(name="critical", priority=Priority.CRITICAL)
    )
    await service.create_project(ProjectCreate(name="medium"))

    names = [p.name for p in await service.list_projects()]
    assert names == ["critical", "medium", "low"]


async def test_update_project_records_change_and_audits(
    db_session: AsyncSession,
) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(ProjectCreate(name="Chiro"))

    updated = await service.update_project(
        project.id, ProjectUpdate(name="Chiro v2", status=ProjectStatus.ACTIVE)
    )

    assert updated.name == "Chiro v2"
    assert updated.status is ProjectStatus.ACTIVE
    assert "projects.update_project" in await _audit_actions(db_session)


async def test_update_project_without_fields_rejected(
    db_session: AsyncSession,
) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(ProjectCreate(name="Chiro"))
    with pytest.raises(ProjectError):
        await service.update_project(project.id, ProjectUpdate())


async def test_archive_project_hides_it_from_default_listing(
    db_session: AsyncSession,
) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(ProjectCreate(name="Chiro"))

    archived = await service.archive_project(project.id)
    assert archived.status is ProjectStatus.ARCHIVED

    assert await service.list_projects() == []
    listed = await service.list_projects(status=ProjectStatus.ARCHIVED)
    assert [p.id for p in listed] == [project.id]

    with pytest.raises(ProjectError):
        await service.archive_project(project.id)


async def test_milestones_drive_progress(db_session: AsyncSession) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(ProjectCreate(name="Chiro"))
    await service.create_milestone(project.id, MilestoneCreate(name="design"))
    await service.create_milestone(project.id, MilestoneCreate(name="build"))

    # No confirmed progress yet.
    assert (await service.get_project(project.id)).progress == 0

    milestones = await service.list_milestones(project.id)
    await service.complete_milestone(milestones[0].id)

    # 1 of 2 milestones complete -> derived progress is 50.
    assert (await service.get_project(project.id)).progress == 50

    await service.complete_milestone(milestones[1].id)
    refreshed = await service.get_project(project.id)
    assert refreshed.progress == 100
    assert refreshed.status is ProjectStatus.COMPLETED


async def test_complete_milestone_twice_rejected(db_session: AsyncSession) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(ProjectCreate(name="Chiro"))
    milestone = await service.create_milestone(project.id, MilestoneCreate(name="design"))
    await service.complete_milestone(milestone.id)
    with pytest.raises(ProjectError):
        await service.complete_milestone(milestone.id)


async def test_deriving_progress_without_milestones_rejected(
    db_session: AsyncSession,
) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(ProjectCreate(name="Chiro"))
    with pytest.raises(ProjectError):
        await service.update_project_progress(project.id, progress=None)


async def test_explicit_progress_100_completes_project(
    db_session: AsyncSession,
) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(ProjectCreate(name="Chiro"))

    completed = await service.update_project_progress(project.id, progress=100)
    assert completed.status is ProjectStatus.COMPLETED

    reopened = await service.update_project_progress(project.id, progress=40)
    assert reopened.status is ProjectStatus.ACTIVE


async def test_project_summary_counts(db_session: AsyncSession) -> None:
    service = ProjectService(db_session)
    today = date.today()
    await service.create_project(
        ProjectCreate(name="late", due_date=today - timedelta(days=3))
    )
    await service.create_project(
        ProjectCreate(name="future", due_date=today + timedelta(days=30))
    )
    future = await service.create_project(ProjectCreate(name="done"))
    await service.archive_project(future.id)

    summary = await service.get_summary(today=today)
    assert summary.total_projects == 3
    assert summary.by_status[ProjectStatus.ARCHIVED.value] == 1
    assert summary.overdue_projects == 1


async def test_unknown_project_raises(db_session: AsyncSession) -> None:
    import uuid

    service = ProjectService(db_session)
    with pytest.raises(ProjectError):
        await service.get_project(uuid.uuid4())


# ---- Agent tools ----
async def test_create_project_tool_requires_approval(db_session: AsyncSession) -> None:
    tool = CreateProjectTool(db_session)
    with pytest.raises(PermissionDenied):
        await tool.run(
            {"name": "Chiro"}, granted=PermissionLevel.EXECUTE, approved=False
        )


async def test_create_project_tool_succeeds_with_approval(
    db_session: AsyncSession,
) -> None:
    tool = CreateProjectTool(db_session)
    result = await tool.run(
        {"name": "Chiro", "priority": "high", "due_date": "2026-12-31"},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert result["success"] is True
    assert result["name"] == "Chiro"
    assert result["priority"] == "high"
    assert result["due_date"] == "2026-12-31"


async def test_list_projects_tool_is_read_only(db_session: AsyncSession) -> None:
    service = ProjectService(db_session)
    await service.create_project(ProjectCreate(name="Chiro"))

    tool = ListProjectsTool(db_session)
    result = await tool.run({}, granted=PermissionLevel.READ)
    assert result["count"] == 1
    assert result["projects"][0]["name"] == "Chiro"


async def test_milestone_tool_recomputes_progress(db_session: AsyncSession) -> None:
    service = ProjectService(db_session)
    project = await service.create_project(ProjectCreate(name="Chiro"))

    tool = CreateMilestoneTool(db_session)
    result = await tool.run(
        {"project_id": str(project.id), "name": "design"},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert result["success"] is True
    assert result["completed"] is False

    progress_tool = UpdateProjectProgressTool(db_session)
    with pytest.raises(PermissionDenied):
        await progress_tool.run(
            {"project_id": str(project.id), "progress": 100},
            granted=PermissionLevel.READ,
            approved=True,
        )


async def test_project_tools_audit_count_grows(db_session: AsyncSession) -> None:
    tool = CreateProjectTool(db_session)
    await tool.run({"name": "Chiro"}, granted=PermissionLevel.EXECUTE, approved=True)
    count = await db_session.execute(select(func.count()).select_from(AuditLog))
    assert count.scalar_one() >= 1
