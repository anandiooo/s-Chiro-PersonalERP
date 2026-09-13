"""Notion integration endpoints (Phase 7).

Same guards as the other integrations: disabled means 404, enabled without
credentials means 503.

Spec reference: sections 22, 25.
"""

from __future__ import annotations

import uuid

from core.config import Settings, get_settings
from core.logging import get_logger
from domains.tasks.service import TaskError, TaskService
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.database.session import get_session
from infrastructure.notion.adapter import NotionAdapter
from infrastructure.notion.client import NotionClient, NotionError

logger = get_logger("chiro.notion.api")

router = APIRouter(prefix="/integrations/notion", tags=["integrations"])


class CreatePageRequest(BaseModel):
    """Input for pushing a Chiro task to Notion."""

    task_id: uuid.UUID


class PageResponse(BaseModel):
    """A Notion page as Chiro reports it."""

    id: str
    title: str
    url: str


def get_notion_client(settings: Settings = Depends(get_settings)) -> NotionClient:
    """Build a client from configuration (overridable in tests)."""
    if not settings.notion_enabled:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "notion integration is disabled"
        )
    try:
        return NotionClient(
            settings.notion_token,
            settings.notion_database_id,
            title_property=settings.notion_title_property,
            base_url=settings.notion_base_url,
            api_version=settings.notion_api_version,
        )
    except NotionError as exc:
        logger.warning("notion.not_configured", extra={"error": str(exc)})
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.post("/pages", response_model=PageResponse, status_code=status.HTTP_201_CREATED)
async def create_page(
    payload: CreatePageRequest,
    session: AsyncSession = Depends(get_session),
    client: NotionClient = Depends(get_notion_client),
) -> PageResponse:
    """Append a Notion page for one Chiro task."""
    try:
        task = await TaskService(session, source="notion").get_task(payload.task_id)
    except TaskError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    try:
        page = await NotionAdapter(client).append_task(task)
    except NotionError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return PageResponse(id=page.id, title=page.title, url=page.url)


@router.get("/pages", response_model=list[PageResponse])
async def list_pages(
    limit: int = 20,
    client: NotionClient = Depends(get_notion_client),
) -> list[PageResponse]:
    """List recent pages in the configured database."""
    if not (1 <= limit <= 100):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "limit must be 1-100")
    try:
        pages = await NotionAdapter(client).recent_pages(limit=limit)
    except NotionError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return [PageResponse(**page) for page in pages]
