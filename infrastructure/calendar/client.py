"""Google Calendar API client (Phase 7).

Two things make this different from the other integrations:

- **Authentication is OAuth2, not a static key.** A Google access token dies
  within the hour, so the client exchanges the long-lived refresh token for one
  and caches it until shortly before it expires. Holding a dead bearer token that
  happened to work during setup is the classic way this integration silently
  rots.
- **A deadline is an all-day event.** Chiro tasks carry a date, not a time, so
  the event is created with ``date`` (not ``dateTime``). Google treats the end
  date as *exclusive*, so a task due on the 20th is sent as 20th -> 21st. Getting
  that wrong produces a zero-length event that the calendar UI drops.

Spec reference: sections 22, 25.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from infrastructure.http import IntegrationError, request_json

# Refresh a little before the token actually dies, so a request cannot be
# assembled with a token that expires in flight.
_TOKEN_SAFETY_MARGIN_SECONDS = 60.0
_DEFAULT_TOKEN_LIFETIME_SECONDS = 3600.0


class CalendarError(IntegrationError):
    """Raised when Google Calendar rejects a request or is unreachable."""

    integration = "calendar"


@dataclass(frozen=True)
class CalendarEvent:
    """A calendar event, normalized to the fields Chiro cares about."""

    id: str
    summary: str
    start: str
    end: str

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> CalendarEvent:
        start = payload.get("start") or {}
        end = payload.get("end") or {}
        return cls(
            id=str(payload.get("id") or ""),
            summary=str(payload.get("summary") or ""),
            start=str(start.get("date") or start.get("dateTime") or ""),
            end=str(end.get("date") or end.get("dateTime") or ""),
        )


def all_day_span(day: date) -> dict[str, dict[str, str]]:
    """Build the ``start``/``end`` pair for a single all-day event."""
    return {
        "start": {"date": day.isoformat()},
        "end": {"date": (day + timedelta(days=1)).isoformat()},
    }


class CalendarClient:
    """Minimal Google Calendar client (list, create, patch, delete)."""

    def __init__(
        self,
        *,
        calendar_id: str = "primary",
        client_id: str,
        client_secret: str,
        refresh_token: str,
        base_url: str = "https://www.googleapis.com/calendar/v3",
        token_url: str = "https://oauth2.googleapis.com/token",
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        missing = [
            name
            for name, value in (
                ("client id", client_id),
                ("client secret", client_secret),
                ("refresh token", refresh_token),
            )
            if not value
        ]
        if missing:
            raise CalendarError(f"missing credentials: {', '.join(missing)}")
        self._calendar_id = calendar_id or "primary"
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._base_url = base_url.rstrip("/")
        self._token_url = token_url
        self._timeout = timeout_seconds
        self._transport = transport
        self._token: str | None = None
        self._token_expires_at = 0.0

    def __repr__(self) -> str:
        """Never render the credentials, even in a traceback."""
        return f"CalendarClient(calendar_id={self._calendar_id!r})"

    # ---- Authentication ----
    async def access_token(self) -> str:
        """Return a usable access token, exchanging the refresh token if needed."""
        now = time.monotonic()
        if self._token and now < self._token_expires_at:
            return self._token

        data = await request_json(
            method="POST",
            url=self._token_url,
            headers={},
            form={
                "grant_type": "refresh_token",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "refresh_token": self._refresh_token,
            },
            error_cls=CalendarError,
            timeout_seconds=self._timeout,
            transport=self._transport,
        )
        token = (data or {}).get("access_token")
        if not token:
            raise CalendarError("token endpoint returned no access_token")
        try:
            lifetime = float((data or {}).get("expires_in") or _DEFAULT_TOKEN_LIFETIME_SECONDS)
        except (TypeError, ValueError):
            lifetime = _DEFAULT_TOKEN_LIFETIME_SECONDS

        self._token = str(token)
        self._token_expires_at = now + max(
            lifetime - _TOKEN_SAFETY_MARGIN_SECONDS, 0.0
        )
        return self._token

    async def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {await self.access_token()}",
            "Content-Type": "application/json",
        }

    # ---- Events ----
    async def list_events(
        self,
        *,
        time_min: datetime,
        time_max: datetime,
        limit: int = 50,
    ) -> list[CalendarEvent]:
        """Events in ``[time_min, time_max)``, expanded and time-ordered."""
        data = await request_json(
            method="GET",
            url=f"{self._base_url}/calendars/{self._calendar_id}/events",
            headers=await self._headers(),
            params={
                "timeMin": _rfc3339(time_min),
                "timeMax": _rfc3339(time_max),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": max(1, min(limit, 250)),
            },
            error_cls=CalendarError,
            timeout_seconds=self._timeout,
            transport=self._transport,
        )
        return [CalendarEvent.from_api(item) for item in (data or {}).get("items", [])]

    async def upcoming_events(
        self, *, days: int = 7, now: datetime | None = None
    ) -> list[CalendarEvent]:
        """Events between midnight today and ``days`` days from now."""
        now = now or datetime.now(UTC)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.list_events(
            time_min=start, time_max=start + timedelta(days=max(days, 0))
        )

    async def create_event(
        self,
        *,
        summary: str,
        day: date,
        description: str | None = None,
    ) -> CalendarEvent:
        """Create a single all-day event."""
        payload: dict[str, Any] = {"summary": summary, **all_day_span(day)}
        if description:
            payload["description"] = description
        data = await request_json(
            method="POST",
            url=f"{self._base_url}/calendars/{self._calendar_id}/events",
            headers=await self._headers(),
            payload=payload,
            error_cls=CalendarError,
            timeout_seconds=self._timeout,
            transport=self._transport,
            expect=(200, 201),
        )
        return CalendarEvent.from_api(data)

    async def patch_event(
        self,
        event_id: str,
        *,
        day: date | None = None,
        summary: str | None = None,
        description: str | None = None,
    ) -> CalendarEvent:
        """Change an existing event, leaving the untouched fields alone."""
        payload: dict[str, Any] = {}
        if summary is not None:
            payload["summary"] = summary
        if description is not None:
            payload["description"] = description
        if day is not None:
            payload.update(all_day_span(day))
        data = await request_json(
            method="PATCH",
            url=f"{self._base_url}/calendars/{self._calendar_id}/events/{event_id}",
            headers=await self._headers(),
            payload=payload,
            error_cls=CalendarError,
            timeout_seconds=self._timeout,
            transport=self._transport,
        )
        return CalendarEvent.from_api(data)

    async def delete_event(self, event_id: str) -> bool:
        """Delete an event. Google answers 204 with an empty body."""
        await request_json(
            method="DELETE",
            url=f"{self._base_url}/calendars/{self._calendar_id}/events/{event_id}",
            headers=await self._headers(),
            error_cls=CalendarError,
            timeout_seconds=self._timeout,
            transport=self._transport,
            expect=(200, 204),
        )
        return True


def _rfc3339(moment: datetime) -> str:
    """RFC3339 with a Z suffix, which is what the Calendar API expects."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
