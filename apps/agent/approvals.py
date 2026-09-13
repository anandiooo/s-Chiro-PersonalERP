"""Pending approvals per conversation (Phase 3/4).

A chat message is not an approval. When the agent wants to do something that needs
one (spec 13), it holds the action and asks. For that question to be answerable,
the action has to be remembered until the user replies -- which is what this store
does.

Design notes:

- keyed by conversation id, so two chats never see each other's pending action;
- in-process and bounded: the same trade-off already documented for the scheduler
  (no Redis yet, spec RULE 11). A restart loses pending approvals, which is safe:
  the worst case is that the user is asked again;
- the store holds *planned calls*, never credentials or session state, and a
  pending entry is consumed (popped) the moment it is executed, so an approval can
  never be replayed twice.

Spec reference: sections 13, 16, 23, 36 (RULE 11).
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
from functools import lru_cache

from agent.planner.planner import PlannedCall

# How many conversations may have a pending approval at once.
MAX_CONVERSATIONS = 500

DEFAULT_CONVERSATION = "default"


class PendingApprovalStore:
    """Remembers the last action awaiting approval, per conversation."""

    def __init__(self, *, max_conversations: int = MAX_CONVERSATIONS) -> None:
        if max_conversations <= 0:
            raise ValueError("max_conversations must be positive")
        self._max = max_conversations
        self._pending: OrderedDict[str, tuple[PlannedCall, ...]] = OrderedDict()

    def remember(self, conversation_id: str | None, calls: Sequence[PlannedCall]) -> None:
        """Store the calls awaiting approval, replacing any previous entry."""
        key = conversation_id or DEFAULT_CONVERSATION
        if not calls:
            self.clear(key)
            return
        self._pending[key] = tuple(calls)
        self._pending.move_to_end(key)
        while len(self._pending) > self._max:
            self._pending.popitem(last=False)

    def peek(self, conversation_id: str | None) -> tuple[PlannedCall, ...]:
        """Return the pending calls without consuming them."""
        return self._pending.get(conversation_id or DEFAULT_CONVERSATION, ())

    def has(self, conversation_id: str | None) -> bool:
        return bool(self.peek(conversation_id))

    def take(self, conversation_id: str | None) -> tuple[PlannedCall, ...]:
        """Consume and return the pending calls (they cannot be replayed)."""
        return self._pending.pop(conversation_id or DEFAULT_CONVERSATION, ())

    def clear(self, conversation_id: str | None) -> None:
        self._pending.pop(conversation_id or DEFAULT_CONVERSATION, None)

    def __len__(self) -> int:
        return len(self._pending)


@lru_cache(maxsize=1)
def get_approval_store() -> PendingApprovalStore:
    """The process-wide store shared by every channel.

    Approvals are per-conversation, so one shared instance is correct: a Telegram
    chat and an HTTP client with the same conversation id are the same
    conversation anyway, and different ids never collide.
    """
    return PendingApprovalStore()
