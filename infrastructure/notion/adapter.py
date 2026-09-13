"""Notion adapter (Phase 7).

Turns a Chiro task into a Notion page: the title carries the task, the page body
carries the details. The body is used rather than database columns because page
blocks need no schema agreement -- see the client's module docstring.

Spec reference: sections 22, 25.
"""

from __future__ import annotations

from typing import Any

from domains.tasks.models import Task

from infrastructure.notion.client import NotionClient, PageRef


def page_body_for_task(task: Task) -> list[str]:
    """Render a task as the lines of a Notion page body."""
    lines = [
        f"Chiro task: {task.id}",
        f"Status: {task.status.value}",
        f"Prioritas: {task.priority.value}",
        f"Due: {task.due_date.isoformat() if task.due_date else '-'}",
    ]
    if task.tags:
        lines.append(f"Tag: {', '.join(str(tag) for tag in task.tags)}")
    if task.description:
        lines.append(task.description)
    return lines


class NotionAdapter:
    """Bridges Chiro tasks and Notion pages."""

    def __init__(self, client: NotionClient) -> None:
        self.client = client

    async def append_task(self, task: Task) -> PageRef:
        """Append the task to the configured database."""
        return await self.client.create_page(
            title=task.title, body=page_body_for_task(task)
        )

    async def recent_pages(self, *, limit: int = 20) -> list[dict[str, Any]]:
        """Pages in a shape the agent and the API can both return."""
        pages = await self.client.query_database(limit=limit)
        return [{"id": page.id, "title": page.title, "url": page.url} for page in pages]
