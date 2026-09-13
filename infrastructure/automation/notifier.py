"""Notifiers for scheduled jobs (Phase 6).

A notifier delivers automation output to the user. Keeping it behind a tiny
protocol means the scheduler has no idea whether it is talking to Telegram, a log
file, or nothing at all (spec RULE 9: integrations behind adapters).

Spec reference: sections 22, 23.
"""

from __future__ import annotations

from typing import Protocol

from core.logging import get_logger

logger = get_logger("chiro.notifier")


class Notifier(Protocol):
    """Anything that can deliver a proactive message to the user."""

    async def notify(self, message: str) -> bool:
        """Deliver ``message``; return whether delivery succeeded."""
        ...


class LogNotifier:
    """Fallback notifier: writes the message to the log.

    Used when no chat channel is configured, so automation still leaves a trace
    instead of silently doing nothing.
    """

    async def notify(self, message: str) -> bool:
        logger.info("notifier.message", extra={"chars": len(message)})
        logger.info("notifier.body", extra={"message": message})
        return True


class RecordingNotifier:
    """Test double: keeps every message in memory."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    async def notify(self, message: str) -> bool:
        self.messages.append(message)
        return True


class ChatNotifier:
    """Delivers automation output through a chat adapter (e.g. Telegram)."""

    def __init__(self, sender: object, chat_id: str) -> None:
        self._sender = sender
        self._chat_id = chat_id

    async def notify(self, message: str) -> bool:
        send = getattr(self._sender, "send_message", None)
        if send is None:  # pragma: no cover - misconfiguration guard
            logger.warning("notifier.no_send_message")
            return False
        result: bool = await send(self._chat_id, message)
        return result
