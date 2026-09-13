"""GitHub integration endpoints (Phase 7).

Guarded exactly like the Telegram webhook: a disabled integration is *absent*
(404) rather than present-and-broken, and an enabled one without credentials
answers 503 instead of pretending to work. Both facts are useful to the caller;
neither leaks a token (spec 25).

The router owns no business logic. It resolves the task through ``TaskService``
and hands it to the adapter, so the mapping to GitHub lives in one place
(spec RULE 9).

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
from infrastructure.github.adapter import GitHubAdapter
from infrastructure.github.client import GitHubClient, GitHubError

logger = get_logger("chiro.github.api")

router = APIRouter(prefix="/integrations/github", tags=["integrations"])


class CreateIssueRequest(BaseModel):
    """Input for pushing a Chiro task to GitHub."""

    task_id: uuid.UUID


class IssueResponse(BaseModel):
    """A GitHub issue as Chiro reports it."""

    number: int
    title: str
    url: str
    state: str


def get_github_client(settings: Settings = Depends(get_settings)) -> GitHubClient:
    """Build a client from configuration (overridable in tests)."""
    if not settings.github_enabled:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "github integration is disabled"
        )
    try:
        return GitHubClient(
            settings.github_token,
            settings.github_repository,
            base_url=settings.github_base_url,
        )
    except GitHubError as exc:
        logger.warning("github.not_configured", extra={"error": str(exc)})
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.post("/issues", response_model=IssueResponse, status_code=status.HTTP_201_CREATED)
async def create_issue(
    payload: CreateIssueRequest,
    session: AsyncSession = Depends(get_session),
    client: GitHubClient = Depends(get_github_client),
) -> IssueResponse:
    """Open a GitHub issue for one Chiro task."""
    try:
        task = await TaskService(session, source="github").get_task(payload.task_id)
    except TaskError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    try:
        issue = await GitHubAdapter(client).open_issue_for_task(task)
    except GitHubError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return IssueResponse(
        number=issue.number, title=issue.title, url=issue.url, state=issue.state
    )


@router.get("/issues", response_model=list[IssueResponse])
async def list_issues(
    limit: int = 20,
    client: GitHubClient = Depends(get_github_client),
) -> list[IssueResponse]:
    """List open issues on the configured repository."""
    if not (1 <= limit <= 100):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "limit must be 1-100")
    try:
        issues = await GitHubAdapter(client).open_issues(limit=limit)
    except GitHubError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return [IssueResponse(**issue) for issue in issues]
