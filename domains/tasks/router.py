"""Task API router (Phase 1).

Thin HTTP layer over ``TaskService`` (never repositories/SQL directly).

Spec reference: sections 6, 17.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from infrastructure.database.session import get_session
from sqlalchemy.ext.asyncio import AsyncSession

from domains.tasks.models import TaskStatus
from domains.tasks.schemas import (
    TaskCreate,
    TaskRead,
    TaskSummary,
    TaskUpdate,
)
from domains.tasks.service import TaskError, TaskService

router = APIRouter(prefix="/tasks", tags=["tasks"])


def get_service(session: AsyncSession = Depends(get_session)) -> TaskService:
    return TaskService(session, source="api")


def _http_error(exc: TaskError) -> HTTPException:
    code = (
        status.HTTP_404_NOT_FOUND
        if "not found" in str(exc)
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(code, str(exc))


@router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate, service: TaskService = Depends(get_service)
) -> TaskRead:
    try:
        task = await service.create_task(payload)
    except TaskError as exc:
        raise _http_error(exc) from exc
    return TaskRead.model_validate(task)


@router.get("", response_model=list[TaskRead])
async def list_tasks(
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    project_id: uuid.UUID | None = Query(default=None),
    open_only: bool = Query(
        default=True,
        description=(
            "Return only unfinished tasks (default). Passing 'status' overrides "
            "this, and open_only=false returns everything."
        ),
    ),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    service: TaskService = Depends(get_service),
) -> list[TaskRead]:
    tasks = await service.list_tasks(
        status=status_filter,
        project_id=project_id,
        open_only=open_only,
        limit=limit,
        offset=offset,
    )
    return [TaskRead.model_validate(t) for t in tasks]


@router.get("/summary", response_model=TaskSummary)
async def get_summary(service: TaskService = Depends(get_service)) -> TaskSummary:
    return await service.get_summary()


@router.get("/overdue", response_model=list[TaskRead])
async def list_overdue(
    limit: int = Query(default=100, ge=1, le=500),
    service: TaskService = Depends(get_service),
) -> list[TaskRead]:
    tasks = await service.get_overdue_tasks(limit=limit)
    return [TaskRead.model_validate(t) for t in tasks]


@router.get("/upcoming", response_model=list[TaskRead])
async def list_upcoming(
    days: int = Query(default=7, ge=0, le=365),
    limit: int = Query(default=100, ge=1, le=500),
    service: TaskService = Depends(get_service),
) -> list[TaskRead]:
    tasks = await service.get_upcoming_tasks(days=days, limit=limit)
    return [TaskRead.model_validate(t) for t in tasks]


@router.get("/{task_id}", response_model=TaskRead)
async def get_task(
    task_id: uuid.UUID, service: TaskService = Depends(get_service)
) -> TaskRead:
    try:
        task = await service.get_task(task_id)
    except TaskError as exc:
        raise _http_error(exc) from exc
    return TaskRead.model_validate(task)


@router.patch("/{task_id}", response_model=TaskRead)
async def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    service: TaskService = Depends(get_service),
) -> TaskRead:
    try:
        task = await service.update_task(task_id, payload)
    except TaskError as exc:
        raise _http_error(exc) from exc
    return TaskRead.model_validate(task)


@router.post("/{task_id}/complete", response_model=TaskRead)
async def complete_task(
    task_id: uuid.UUID,
    force: bool = Query(default=False),
    service: TaskService = Depends(get_service),
) -> TaskRead:
    try:
        task = await service.complete_task(task_id, force=force)
    except TaskError as exc:
        raise _http_error(exc) from exc
    return TaskRead.model_validate(task)


@router.post("/{task_id}/cancel", response_model=TaskRead)
async def cancel_task(
    task_id: uuid.UUID, service: TaskService = Depends(get_service)
) -> TaskRead:
    try:
        task = await service.cancel_task(task_id)
    except TaskError as exc:
        raise _http_error(exc) from exc
    return TaskRead.model_validate(task)


@router.get("/{task_id}/blockers", response_model=list[TaskRead])
async def list_blockers(
    task_id: uuid.UUID, service: TaskService = Depends(get_service)
) -> list[TaskRead]:
    try:
        blockers = await service.get_blockers(task_id)
    except TaskError as exc:
        raise _http_error(exc) from exc
    return [TaskRead.model_validate(t) for t in blockers]


@router.post(
    "/{task_id}/dependencies",
    response_model=TaskRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_dependency(
    task_id: uuid.UUID,
    depends_on_id: uuid.UUID = Query(...),
    service: TaskService = Depends(get_service),
) -> TaskRead:
    try:
        await service.add_dependency(task_id, depends_on_id)
        task = await service.get_task(task_id)
    except TaskError as exc:
        raise _http_error(exc) from exc
    return TaskRead.model_validate(task)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: uuid.UUID, service: TaskService = Depends(get_service)
) -> Response:
    try:
        await service.delete_task(task_id)
    except TaskError as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
