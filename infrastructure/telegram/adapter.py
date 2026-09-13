"""Telegram channel adapter (Phase 4).

The flow is exactly the one spec section 21 prescribes::

    Telegram -> adapter -> Chiro agent -> tools -> services -> database

No ERP logic and no SQL live here. The adapter's whole job is:

1. parse an incoming update into a normalized message;
2. enforce access control (only configured chat ids are served -- and an empty
   allow-list denies everyone: fail closed, spec 25);
3. hand the text to the agent with a configured permission cap;
4. deliver the agent's reply back through the ``MessageSender`` adapter.

OpenClaw, when it is introduced as the runtime/channel layer, sits in front of
this same adapter; the message contract does not change.

Spec reference: sections 21, 22, 25, 34.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from apps.agent.approvals import PendingApprovalStore
from apps.agent.graph import AgentRunner, build_context
from core.logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from agent.llm.base import LLMProvider
from agent.memory.base import MemoryStore
from agent.permissions.levels import PermissionLevel
from agent.tools.registry import ToolRegistry
from infrastructure.telegram.client import MessageSender

logger = get_logger("chiro.telegram")


@dataclass(frozen=True)
class IncomingMessage:
    """A normalized inbound chat message."""

    chat_id: str
    text: str
    sender_id: str | None = None
    message_id: str | None = None
    username: str | None = None

    @classmethod
    def from_update(cls, update: dict[str, Any]) -> IncomingMessage | None:
        """Parse a Telegram update payload; ``None`` for updates we do not serve.

        Non-message updates (edits, joins, reactions...) are ignored rather than
        guessed at.
        """
        message = update.get("message") or update.get("edited_message")
        if not isinstance(message, dict):
            return None
        text = message.get("text")
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if not text or chat_id is None:
            return None

        sender = message.get("from") or {}
        return cls(
            chat_id=str(chat_id),
            text=str(text),
            sender_id=str(sender.get("id")) if sender.get("id") is not None else None,
            message_id=str(message.get("message_id")) if message.get("message_id") else None,
            username=sender.get("username"),
        )


@dataclass(frozen=True)
class AccessDecision:
    """Result of the chat allow-list check."""

    allowed: bool
    reason: str


class TelegramAccessPolicy:
    """Deterministic chat allow-list (never delegated to the LLM, spec RULE 3)."""

    def __init__(self, allowed_chat_ids: str | None) -> None:
        self.allowed = {
            item.strip() for item in (allowed_chat_ids or "").split(",") if item.strip()
        }

    def check(self, chat_id: str) -> AccessDecision:
        if not self.allowed:
            return AccessDecision(
                allowed=False,
                reason="no chat ids configured; Telegram access is closed",
            )
        if chat_id in self.allowed:
            return AccessDecision(allowed=True, reason="allowed")
        return AccessDecision(allowed=False, reason=f"chat {chat_id} is not allowed")


class TelegramAdapter:
    """Bridges Telegram updates to the Chiro agent."""

    def __init__(
        self,
        *,
        sender: MessageSender,
        registry: ToolRegistry,
        access_policy: TelegramAccessPolicy,
        llm: LLMProvider | None = None,
        memory: MemoryStore | None = None,
        approvals: PendingApprovalStore | None = None,
        granted: PermissionLevel = PermissionLevel.EXECUTE,
        require_approval: bool = True,
        max_retries: int = 1,
    ) -> None:
        self.sender = sender
        self.registry = registry
        self.access_policy = access_policy
        self.llm = llm
        self.memory = memory
        self.approvals = approvals
        self.granted = granted
        self.require_approval = require_approval
        self.max_retries = max_retries

    async def handle_update(self, session: AsyncSession, update: dict[str, Any]) -> str | None:
        """Process one raw update; returns the reply text (or ``None`` if ignored)."""
        message = IncomingMessage.from_update(update)
        if message is None:
            logger.info("telegram.ignored", extra={"reason": "unsupported update"})
            return None

        decision = self.access_policy.check(message.chat_id)
        if not decision.allowed:
            # Do not reveal whether the bot exists or who may use it.
            logger.warning(
                "telegram.rejected",
                extra={"chat_id": message.chat_id, "reason": decision.reason},
            )
            return None

        context = build_context(
            session,
            registry=self.registry,
            llm=self.llm,
            memory=self.memory,
            approvals=self.approvals,
            granted=self.granted,
            # With approval required, a state-changing action is held and the user
            # confirms with "ya" on the next message. With it disabled, the user's
            # own message authorises routine actions -- the granted level still
            # caps what that can reach (never AUTONOMOUS).
            approved=not self.require_approval,
            user_id=message.sender_id,
            conversation_id=message.chat_id,
            source="telegram",
            max_retries=self.max_retries,
        )
        state = await AgentRunner(context).run(
            message.text,
            user_id=message.sender_id,
            conversation_id=message.chat_id,
            granted=self.granted,
            approved=not self.require_approval,
        )

        reply = state.final_response or "Aku belum bisa menjawab itu."
        await self.sender.send_message(message.chat_id, reply)
        return reply
