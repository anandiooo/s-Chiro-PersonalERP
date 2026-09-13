"""Telegram Bot API adapter (Phase 4).

An outbound adapter over ``httpx``. External integrations live behind adapters
(spec RULE 9) so the transport can be swapped -- or fronted by OpenClaw -- without
touching any ERP or agent code.

The bot token comes from configuration and is never logged (spec 25).

Spec reference: sections 21, 22, 25.
"""

from __future__ import annotations

from typing import Any, Protocol

import httpx
from core.logging import get_logger

logger = get_logger("chiro.telegram")

_API_BASE = "https://api.telegram.org"


class MessageSender(Protocol):
    """Anything that can deliver a text message to a chat."""

    async def send_message(self, chat_id: str, text: str) -> bool:
        """Deliver ``text`` to ``chat_id``; return whether it was accepted."""
        ...


class TelegramError(Exception):
    """Raised when the Telegram API rejects a request."""


class TelegramClient:
    """Minimal Telegram Bot API client (sendMessage only)."""

    def __init__(
        self, bot_token: str, *, base_url: str = _API_BASE, timeout_seconds: float = 15.0
    ) -> None:
        if not bot_token:
            raise TelegramError("telegram bot token is not configured")
        self._token = bot_token
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    def _url(self, method: str) -> str:
        return f"{self._base_url}/bot{self._token}/{method}"

    async def send_message(self, chat_id: str, text: str) -> bool:
        """Send a text message. Returns ``False`` instead of raising on failure.

        A delivery failure must never take down the agent turn that produced the
        message; the failure is logged and reported to the caller.
        """
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text[:4096],  # Telegram's hard limit
            "disable_web_page_preview": True,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(self._url("sendMessage"), json=payload)
        except httpx.HTTPError as exc:
            logger.warning("telegram.send_failed", extra={"chat_id": chat_id, "error": str(exc)})
            return False

        if response.status_code >= 400:
            logger.warning(
                "telegram.send_rejected",
                extra={"chat_id": chat_id, "status": response.status_code},
            )
            return False

        logger.info("telegram.sent", extra={"chat_id": chat_id, "chars": len(text)})
        return True
