"""Google Calendar adapter (Phase 7).

A Chiro task with a due date becomes an all-day calendar event; the event carries
enough text to identify the task it came from, so a reschedule can be matched
back up without Chiro having to store the event id anywhere.

Tasks without a due date produce nothing. An event has to sit on a day, and
inventing one is exactly the kind of guess this codebase refuses to make.

Spec reference: sections 22, 25.
"""

from __future__ import annotations

from typing import Any

from domains.tasks.models import Task

from infrastructure.calendar.client import CalendarClient, CalendarEvent


def event_summary_for_task(task: Task) -> str:
    """The event title. The task title as written -- no decoration."""
    return task.title


def event_description_for_task(task: Task) -> str:
    """The event body: what the task is and where it lives in Chiro."""
    lines = [
        f"Chiro task: {task.id}",
        f"Status: {task.status.value}",
        f"Prioritas: {task.priority.value}",
    ]
    if task.tags:
        lines.append(f"Tag: {', '.join(str(tag) for tag in task.tags)}")
    if task.description:
        lines.append(task.description)
    return "\n".join(lines)


class CalendarAdapter:
    """Bridges Chiro tasks and calendar events."""

    def __init__(self, client: CalendarClient) -> None:
        self.client = client

    async def schedule_task(self, task: Task) -> CalendarEvent | None:
        """Put the task on the calendar. ``None`` when it has no due date."""
        if task.due_date is None:
            return None
        return await self.client.create_event(
            summary=event_summary_for_task(task),
            day=task.due_date,
            description=event_description_for_task(task),
        )

    async def reschedule(self, event_id: str, task: Task) -> CalendarEvent | None:
        """Move an existing event to the task's current due date."""
        if task.due_date is None:
            return None
        return await self.client.patch_event(
            event_id,
            day=task.due_date,
            summary=event_summary_for_task(task),
            description=event_description_for_task(task),
        )

    async def remove(self, event_id: str) -> bool:
        return await self.client.delete_event(event_id)

    async def upcoming(self, *, days: int = 7) -> list[dict[str, Any]]:
        """Upcoming events in a shape the agent and the API can both return."""
        events = await self.client.upcoming_events(days=days)
        return [
            {
                "id": event.id,
                "summary": event.summary,
                "start": event.start,
                "end": event.end,
            }
            for event in events
        ]
