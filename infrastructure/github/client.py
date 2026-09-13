"""GitHub REST client (Phase 7).

The narrow slice of GitHub that Chiro actually needs: turn a task into an issue,
and read back the issues it can see. Anything wider is a browser session, not an
ERP integration.

The token is held privately and appears in no log line, no error message and no
``repr`` (spec 25).

Spec reference: sections 22, 25.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from infrastructure.http import IntegrationError, request_json

_API_VERSION = "2022-11-28"


class GitHubError(IntegrationError):
    """Raised when GitHub rejects a request or is unreachable."""

    integration = "github"


@dataclass(frozen=True)
class IssueRef:
    """A GitHub issue, normalized to the fields Chiro cares about."""

    number: int
    title: str
    url: str
    state: str

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> IssueRef:
        return cls(
            number=int(payload.get("number") or 0),
            title=str(payload.get("title") or ""),
            url=str(payload.get("html_url") or ""),
            state=str(payload.get("state") or ""),
        )


class GitHubClient:
    """Minimal GitHub client (issues only)."""

    def __init__(
        self,
        token: str,
        repository: str,
        *,
        base_url: str = "https://api.github.com",
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not token:
            raise GitHubError("a token is required")
        owner, _, name = (repository or "").partition("/")
        if not owner or not name:
            raise GitHubError("repository must be configured as 'owner/name'")
        self._token = token
        self._repository = f"{owner}/{name}"
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport

    def __repr__(self) -> str:
        """Never render the token, even in a traceback or a debug print."""
        return f"GitHubClient(repository={self._repository!r})"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": _API_VERSION,
        }

    async def create_issue(
        self, *, title: str, body: str | None = None, labels: list[str] | None = None
    ) -> IssueRef:
        """Open an issue on the configured repository.

        ``labels`` is left empty by default on purpose: GitHub rejects the whole
        request with a 422 when a label does not already exist in the repository,
        so inventing labels here would turn a working integration into a broken
        one the first time it ran.
        """
        payload: dict[str, Any] = {"title": title}
        if body:
            payload["body"] = body
        if labels:
            payload["labels"] = labels
        data = await request_json(
            method="POST",
            url=f"{self._base_url}/repos/{self._repository}/issues",
            headers=self._headers(),
            payload=payload,
            error_cls=GitHubError,
            timeout_seconds=self._timeout,
            transport=self._transport,
            expect=(201,),
        )
        return IssueRef.from_api(data)

    async def list_open_issues(self, *, limit: int = 20) -> list[IssueRef]:
        """List open issues, newest first.

        Pull requests share the issues endpoint and are filtered out: reporting a
        PR as an issue would be quietly wrong.
        """
        data = await request_json(
            method="GET",
            url=f"{self._base_url}/repos/{self._repository}/issues",
            headers=self._headers(),
            params={"state": "open", "per_page": max(1, min(limit, 100))},
            error_cls=GitHubError,
            timeout_seconds=self._timeout,
            transport=self._transport,
        )
        return [
            IssueRef.from_api(item)
            for item in data or []
            if "pull_request" not in item
        ]
