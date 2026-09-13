"""Notion API client (Phase 7).

Chiro appends to one configured database and reads back what is in it. Two
constraints shape the design:

- the title column of a Notion database is named by its creator, and the API
  rejects a page whose properties do not match exactly, so the name comes from
  configuration;
- everything else travels as page *blocks*, which are schema-free. Writing the
  details into properties instead would break the moment the database's columns
  were renamed, for no gain.

Spec reference: sections 22, 25.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from infrastructure.http import IntegrationError, request_json


class NotionError(IntegrationError):
    """Raised when Notion rejects a request or is unreachable."""

    integration = "notion"


@dataclass(frozen=True)
class PageRef:
    """A Notion page, normalized to its id, url and title."""

    id: str
    url: str
    title: str

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> PageRef:
        """Read a page from an API payload.

        The title is found by *type* rather than by column name, so reading works
        even when the database names its title column something unexpected.
        """
        title = ""
        for prop in (payload.get("properties") or {}).values():
            if isinstance(prop, dict) and prop.get("type") == "title":
                texts = prop.get("title") or []
                title = "".join(part.get("plain_text", "") for part in texts)
                break
        return cls(
            id=str(payload.get("id") or ""),
            url=str(payload.get("url") or ""),
            title=title,
        )


def paragraph_block(text: str) -> dict[str, Any]:
    """A single paragraph block carrying ``text``."""
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


class NotionClient:
    """Minimal Notion client (create a page, query the database)."""

    def __init__(
        self,
        token: str,
        database_id: str,
        *,
        title_property: str = "Name",
        base_url: str = "https://api.notion.com/v1",
        api_version: str = "2022-06-28",
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not token:
            raise NotionError("a token is required")
        if not database_id:
            raise NotionError("a database id is required")
        self._token = token
        self._database_id = database_id
        self._title_property = title_property or "Name"
        self._base_url = base_url.rstrip("/")
        self._api_version = api_version
        self._timeout = timeout_seconds
        self._transport = transport

    def __repr__(self) -> str:
        """Never render the token, even in a traceback or a debug print."""
        return f"NotionClient(database_id={self._database_id!r})"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Notion-Version": self._api_version,
            "Content-Type": "application/json",
        }

    async def create_page(
        self, *, title: str, body: list[str] | None = None
    ) -> PageRef:
        """Append a page to the configured database."""
        payload: dict[str, Any] = {
            "parent": {"database_id": self._database_id},
            "properties": {
                self._title_property: {
                    "title": [{"type": "text", "text": {"content": title}}]
                }
            },
        }
        if body:
            payload["children"] = [paragraph_block(line) for line in body]
        data = await request_json(
            method="POST",
            url=f"{self._base_url}/pages",
            headers=self._headers(),
            payload=payload,
            error_cls=NotionError,
            timeout_seconds=self._timeout,
            transport=self._transport,
            expect=(200, 201),
        )
        return PageRef.from_api(data)

    async def query_database(self, *, limit: int = 20) -> list[PageRef]:
        """List pages in the configured database, most recently edited first."""
        data = await request_json(
            method="POST",
            url=f"{self._base_url}/databases/{self._database_id}/query",
            headers=self._headers(),
            payload={
                "page_size": max(1, min(limit, 100)),
                "sorts": [{"timestamp": "last_edited_time", "direction": "descending"}],
            },
            error_cls=NotionError,
            timeout_seconds=self._timeout,
            transport=self._transport,
        )
        return [PageRef.from_api(page) for page in (data or {}).get("results", [])]
