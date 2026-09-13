"""GitHub adapter (Phase 7).

The translation layer: a Chiro task becomes a GitHub issue, and an issue comes
back as something the agent can talk about. Keeping the mapping here -- rather
than in a tool, a router or the client -- means the ERP's task model and GitHub's
issue model can each change without the other noticing (spec RULE 9).

Spec reference: sections 22, 25.
"""

from __future__ import annotations

from typing import Any

from domains.tasks.models import Task

from infrastructure.github.client import GitHubClient, IssueRef


def issue_body_for_task(task: Task) -> str:
    """Render a task as an issue body.

    Deterministic and complete: the task id is included so the issue can be
    traced back to the row that produced it.
    """
    lines = [
        f"Dibuat dari Chiro (task {task.id}).",
        "",
        f"- Status: {task.status.value}",
        f"- Prioritas: {task.priority.value}",
        f"- Due: {task.due_date.isoformat() if task.due_date else '-'}",
    ]
    if task.tags:
        lines.append(f"- Tag: {', '.join(str(tag) for tag in task.tags)}")
    if task.description:
        lines.extend(["", task.description])
    return "\n".join(lines)


class GitHubAdapter:
    """Bridges Chiro tasks and GitHub issues."""

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    async def open_issue_for_task(self, task: Task) -> IssueRef:
        """Open an issue for ``task``. GitHub assigns the number, not Chiro."""
        return await self.client.create_issue(
            title=task.title, body=issue_body_for_task(task)
        )

    async def open_issues(self, *, limit: int = 20) -> list[dict[str, Any]]:
        """Open issues in a shape the agent and the API can both return."""
        issues = await self.client.list_open_issues(limit=limit)
        return [
            {
                "number": issue.number,
                "title": issue.title,
                "state": issue.state,
                "url": issue.url,
            }
            for issue in issues
        ]
