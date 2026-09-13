"""Google Calendar integration adapter (Phase 7).

Transport and translation only. Nothing here knows about the database, and no ERP
business logic lives in it (spec 22): a task goes in, an event comes out.

OAuth2 access is refreshed from a long-lived refresh token, and deadlines are
all-day events -- see ``client`` for why both of those matter.
"""

from infrastructure.calendar.adapter import CalendarAdapter
from infrastructure.calendar.client import (
    CalendarClient,
    CalendarError,
    CalendarEvent,
)
from infrastructure.calendar.router import router as calendar_router

__all__ = [
    "CalendarAdapter",
    "CalendarClient",
    "CalendarError",
    "CalendarEvent",
    "calendar_router",
]
