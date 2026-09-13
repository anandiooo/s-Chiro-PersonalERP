"""Project agent tools (Phase 1).

Concrete ``Tool`` subclasses that call ``ProjectService`` -- never repositories
or SQL (spec RULES 2, 6). Reads are READ; writes are EXECUTE (approval-gated by
the ``Tool`` base, spec RULE 3).

Spec reference: sections 7.2, 12, 13.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from typing import Any

from core.enums import Priority
from domains.projects.models import ProjectStatus
from domains.projects.schemas import MilestoneCreate, ProjectCreate, ProjectUpdate
from domains.projects.service import ProjectService
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.base import Tool
from agent.tools.serializers import milestone_dict, project_dict


class CreateProjectArgs(BaseModel):
    """Input schema for projects.create_project."""

    name: str = Field(min_length=1, max_length=160)
    description: str | None = None
    priority: Priority = Priority.MEDIUM
    start_date: date_type | None = None
    due_date: date_type | None = None


class CreateProjectTool(Tool[CreateProjectArgs]):
    name = "projects.create_project"
    description = "Create a new project with a name, priority and optional deadline."
    input_model = CreateProjectArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = ProjectService(session, source=source)

    async def _run(self, args: CreateProjectArgs) -> dict[str, Any]:
        project = await self._service.create_project(
            ProjectCreate(
                name=args.name,
                description=args.description,
                priority=args.priority,
                start_date=args.start_date,
                due_date=args.due_date,
            )
        )
        return {"success": True, **project_dict(project)}


class ListProjectsArgs(BaseModel):
    """Input schema for projects.list_projects."""

    status: ProjectStatus | None = None
    limit: int = Field(default=20, ge=1, le=100)


class ListProjectsTool(Tool[ListProjectsArgs]):
    name = "projects.list_projects"
    description = (
        "List projects, most important first. Excludes archived projects unless "
        "a status of 'archived' is requested."
    )
    input_model = ListProjectsArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = ProjectService(session, source=source)

    async def _run(self, args: ListProjectsArgs) -> dict[str, Any]:
        projects = await self._service.list_projects(status=args.status, limit=args.limit)
        return {
            "success": True,
            "count": len(projects),
            "projects": [project_dict(p) for p in projects],
        }


class GetProjectArgs(BaseModel):
    """Input schema for projects.get_project."""

    project_id: uuid.UUID


class GetProjectTool(Tool[GetProjectArgs]):
    name = "projects.get_project"
    description = "Fetch one project by id, including its milestones."
    input_model = GetProjectArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = ProjectService(session, source=source)

    async def _run(self, args: GetProjectArgs) -> dict[str, Any]:
        project = await self._service.get_project(args.project_id)
        milestones = await self._service.list_milestones(args.project_id)
        return {
            "success": True,
            **project_dict(project),
            "description": project.description,
            "milestones": [milestone_dict(m) for m in milestones],
        }


class UpdateProjectArgs(BaseModel):
    """Input schema for projects.update_project (partial update)."""

    project_id: uuid.UUID
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    status: ProjectStatus | None = None
    priority: Priority | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    due_date: date_type | None = None


class UpdateProjectTool(Tool[UpdateProjectArgs]):
    name = "projects.update_project"
    description = "Update a project's fields (name, status, priority, progress, due date)."
    input_model = UpdateProjectArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = ProjectService(session, source=source)

    async def _run(self, args: UpdateProjectArgs) -> dict[str, Any]:
        project = await self._service.update_project(
            args.project_id,
            ProjectUpdate(
                name=args.name,
                description=args.description,
                status=args.status,
                priority=args.priority,
                progress=args.progress,
                due_date=args.due_date,
            ),
        )
        return {"success": True, **project_dict(project)}


class ArchiveProjectArgs(BaseModel):
    """Input schema for projects.archive_project."""

    project_id: uuid.UUID


class ArchiveProjectTool(Tool[ArchiveProjectArgs]):
    name = "projects.archive_project"
    description = "Archive a project (hidden from default listings; not deleted)."
    input_model = ArchiveProjectArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = ProjectService(session, source=source)

    async def _run(self, args: ArchiveProjectArgs) -> dict[str, Any]:
        project = await self._service.archive_project(args.project_id)
        return {"success": True, **project_dict(project)}


class CreateMilestoneArgs(BaseModel):
    """Input schema for projects.create_milestone."""

    project_id: uuid.UUID
    name: str = Field(min_length=1, max_length=160)
    due_date: date_type | None = None
    position: int = Field(default=0, ge=0)


class CreateMilestoneTool(Tool[CreateMilestoneArgs]):
    name = "projects.create_milestone"
    description = (
        "Add a milestone to a project. Project progress is recomputed from "
        "milestone completion."
    )
    input_model = CreateMilestoneArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = ProjectService(session, source=source)

    async def _run(self, args: CreateMilestoneArgs) -> dict[str, Any]:
        milestone = await self._service.create_milestone(
            args.project_id,
            MilestoneCreate(
                name=args.name,
                due_date=args.due_date,
                position=args.position,
            ),
        )
        return {"success": True, **milestone_dict(milestone)}


class UpdateProjectProgressArgs(BaseModel):
    """Input schema for projects.update_project_progress."""

    project_id: uuid.UUID
    progress: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Omit to derive progress from completed milestones.",
    )


class UpdateProjectProgressTool(Tool[UpdateProjectProgressArgs]):
    name = "projects.update_project_progress"
    description = (
        "Set project progress (0-100), or omit 'progress' to derive it "
        "deterministically from completed milestones."
    )
    input_model = UpdateProjectProgressArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = ProjectService(session, source=source)

    async def _run(self, args: UpdateProjectProgressArgs) -> dict[str, Any]:
        project = await self._service.update_project_progress(
            args.project_id, progress=args.progress
        )
        return {"success": True, **project_dict(project)}
