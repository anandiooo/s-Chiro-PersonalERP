"""Google Calendar integration endpoints (Phase 7).

Same guards as the other integrations: disabled means 404, enabled without
credentials means 503.

Spec reference: sections 22, 25.
"""

from __future__ import annotations

import uuid

from core.config import Settings, get_settings
from core.logging import get_logger
from domains.tasks.service import TaskError, TaskService
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.calendar.adapter import CalendarAdapter
from infrastructure.calendar.client import CalendarClient, CalendarError
from infrastructure.database.session import get_session

logger = get_logger("chiro.calendar.api")

router = APIRouter(prefix="/integrations/calendar", tags=["integrations"])


class ScheduleTaskRequest(BaseModel):
    """Input for putting a Chiro task on the calendar."""

    task_id: uuid.UUID


class EventResponse(BaseModel):
    """A calendar event as Chiro reports it."""

    id: str
    summary: str
    start: str
    end: str


def get_calendar_client(settings: Settings = Depends(get_settings)) -> CalendarClient:
    """Build a client from configuration (overridable in tests)."""
    if not settings.calendar_enabled:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "calendar integration is disabled"
        )
    try:
        return CalendarClient(
            calendar_id=settings.calendar_id,
            client_id=settings.calendar_client_id,
            client_secret=settings.calendar_client_secret,
            refresh_token=settings.calendar_refresh_token,
            base_url=settings.calendar_base_url,
            token_url=settings.calendar_token_url,
        )
    except CalendarError as exc:
        logger.warning("calendar.not_configured", extra={"error": str(exc)})
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.post(
    "/events", response_model=EventResponse, status_code=status.HTTP_201_CREATED
)
async def schedule_task(
    payload: ScheduleTaskRequest,
    session: AsyncSession = Depends(get_session),
    client: CalendarClient = Depends(get_calendar_client),
) -> EventResponse:
    """Create an all-day event for one Chiro task.

    A task with no due date has no day to sit on, so the request is rejected
    rather than given an invented one.
    """
    try:
        task = await TaskService(session, source="calendar").get_task(payload.task_id)
    except TaskError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    try:
        event = await CalendarAdapter(client).schedule_task(task)
    except CalendarError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if event is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "task has no due date to schedule",
        )
    return EventResponse(
        id=event.id, summary=event.summary, start=event.start, end=event.end
    )


@router.get("/events", response_model=list[EventResponse])
async def list_events(
    days: int = 7,
    client: CalendarClient = Depends(get_calendar_client),
) -> list[EventResponse]:
    """List upcoming calendar events."""
    if not (0 <= days <= 365):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "days must be 0-365")
    try:
        events = await CalendarAdapter(client).upcoming(days=days)
    except CalendarError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return [EventResponse(**event) for event in events]


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: str,
    client: CalendarClient = Depends(get_calendar_client),
) -> Response:
    """Delete a calendar event by id."""
    try:
        await CalendarAdapter(client).remove(event_id)
    except CalendarError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
