"""Project API router (Phase 1).

Thin HTTP layer: validates input via Pydantic, delegates to ``ProjectService``
(never repositories/SQL), returns proper status codes.

Spec reference: sections 6, 17.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from infrastructure.database.session import get_session
from sqlalchemy.ext.asyncio import AsyncSession

from domains.projects.models import ProjectStatus
from domains.projects.schemas import (
    MilestoneCreate,
    MilestoneRead,
    ProjectCreate,
    ProjectRead,
    ProjectSummary,
    ProjectUpdate,
)
from domains.projects.service import ProjectError, ProjectService

router = APIRouter(prefix="/projects", tags=["projects"])


def get_service(session: AsyncSession = Depends(get_session)) -> ProjectService:
    return ProjectService(session, source="api")


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate, service: ProjectService = Depends(get_service)
) -> ProjectRead:
    project = await service.create_project(payload)
    return ProjectRead.model_validate(project)


@router.get("", response_model=list[ProjectRead])
async def list_projects(
    status_filter: ProjectStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: ProjectService = Depends(get_service),
) -> list[ProjectRead]:
    projects = await service.list_projects(
        status=status_filter, limit=limit, offset=offset
    )
    return [ProjectRead.model_validate(p) for p in projects]


@router.get("/summary", response_model=ProjectSummary)
async def get_summary(
    service: ProjectService = Depends(get_service),
) -> ProjectSummary:
    return await service.get_summary()


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(
    project_id: uuid.UUID, service: ProjectService = Depends(get_service)
) -> ProjectRead:
    try:
        project = await service.get_project(project_id)
    except ProjectError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return ProjectRead.model_validate(project)


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    service: ProjectService = Depends(get_service),
) -> ProjectRead:
    try:
        project = await service.update_project(project_id, payload)
    except ProjectError as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(exc)
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(code, str(exc)) from exc
    return ProjectRead.model_validate(project)


@router.post("/{project_id}/archive", response_model=ProjectRead)
async def archive_project(
    project_id: uuid.UUID, service: ProjectService = Depends(get_service)
) -> ProjectRead:
    try:
        project = await service.archive_project(project_id)
    except ProjectError as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(exc)
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(code, str(exc)) from exc
    return ProjectRead.model_validate(project)


@router.get("/{project_id}/milestones", response_model=list[MilestoneRead])
async def list_milestones(
    project_id: uuid.UUID, service: ProjectService = Depends(get_service)
) -> list[MilestoneRead]:
    try:
        milestones = await service.list_milestones(project_id)
    except ProjectError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return [MilestoneRead.model_validate(m) for m in milestones]


@router.post(
    "/{project_id}/milestones",
    response_model=MilestoneRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_milestone(
    project_id: uuid.UUID,
    payload: MilestoneCreate,
    service: ProjectService = Depends(get_service),
) -> MilestoneRead:
    try:
        milestone = await service.create_milestone(project_id, payload)
    except ProjectError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return MilestoneRead.model_validate(milestone)


@router.post("/{project_id}/progress", response_model=ProjectRead)
async def update_progress(
    project_id: uuid.UUID,
    progress: int | None = Query(default=None, ge=0, le=100),
    service: ProjectService = Depends(get_service),
) -> ProjectRead:
    """Set progress explicitly, or omit ``progress`` to derive it from milestones."""
    try:
        project = await service.update_project_progress(project_id, progress=progress)
    except ProjectError as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(exc)
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(code, str(exc)) from exc
    return ProjectRead.model_validate(project)
