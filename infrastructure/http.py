"""Shared plumbing for outbound JSON integrations (Phase 7).

Every external service Chiro talks to -- GitHub, Notion, Google Calendar -- needs
the same four things from its transport, and nothing else:

1. a JSON request with credentials in the headers;
2. a non-2xx status turned into a *typed* error, not a mystery;
3. no credential anywhere near a log line or an error message (spec 25);
4. a way to run the whole thing without a network, so the test suite never leaves
   the machine (spec 19).

The last one is why the transport is injectable: production passes ``None`` and
gets a real connection, tests pass ``httpx.MockTransport`` and get a recording.

Spec reference: sections 19, 22, 25.
"""

from __future__ import annotations

from typing import Any

import httpx
from core.logging import get_logger

logger = get_logger("chiro.integration")

# Truncated so a giant HTML error page cannot flood the log or the response.
_MAX_ERROR_CHARS = 200


class IntegrationError(Exception):
    """Raised when an external service rejects or cannot answer a request."""

    integration = "integration"

    def __init__(self, message: str) -> None:
        super().__init__(f"{self.integration}: {message}")


async def request_json(
    *,
    method: str,
    url: str,
    headers: dict[str, str],
    error_cls: type[IntegrationError],
    payload: Any | None = None,
    form: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    timeout_seconds: float = 15.0,
    transport: httpx.AsyncBaseTransport | None = None,
    expect: tuple[int, ...] = (200,),
) -> Any:
    """Perform one request, returning the decoded JSON body.

    ``payload`` is sent as JSON and ``form`` as ``application/x-www-form-urlencoded``
    -- OAuth2 token endpoints require the latter by specification.

    ``error_cls`` is raised for both transport failures and unexpected statuses,
    carrying the status and a snippet of the response -- enough to debug, and
    nothing that could contain the credential.
    """
    try:
        async with httpx.AsyncClient(
            timeout=timeout_seconds, transport=transport
        ) as client:
            response = await client.request(
                method,
                url,
                headers=headers,
                json=payload,
                data=form,
                params=params,
            )
    except httpx.HTTPError as exc:
        logger.warning("integration.transport_failed", extra={"url": url})
        raise error_cls(f"{method} {url} failed: {exc}") from exc

    if response.status_code not in expect:
        body = response.text[:_MAX_ERROR_CHARS]
        logger.warning(
            "integration.rejected",
            extra={"url": url, "status": response.status_code},
        )
        raise error_cls(f"{method} {url} -> {response.status_code}: {body}")

    if not response.content:
        # 204 No Content, and DELETE in general.
        return None
    try:
        return response.json()
    except ValueError as exc:
        raise error_cls(f"{method} {url} returned a non-JSON body") from exc
