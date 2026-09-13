"""Internal agent API (Phase 3).

Chiro must be usable without Telegram (spec section 21), so the agent is exposed
over HTTP here. This is the clean internal contract that every channel --
Telegram/OpenClaw, the web UI, scripts -- talks to; no channel implements ERP or
agent logic itself.

Safety properties of this endpoint:
- the caller may REQUEST a permission level, but it is capped by configuration
  (``CHIRO_AGENT_MAX_PERMISSION``), so an HTTP caller can never self-grant the
  highest level;
- an EXECUTE-or-above action still needs ``approved=true`` for that request;
- the LLM provider is built lazily and a misconfigured provider degrades to the
  deterministic path instead of failing the request.

Spec reference: sections 13, 17, 21, 25.
"""

from __future__ import annotations

from typing import Any

from core.config import Settings, get_settings
from core.logging import get_logger
from fastapi import APIRouter, Depends, HTTPException, status
from infrastructure.database.session import get_session
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from agent.llm.base import LLMProvider
from agent.llm.errors import LLMError
from agent.llm.factory import build_llm_provider
from agent.memory.base import MemoryStore
from agent.permissions.levels import PermissionLevel
from apps.agent.approvals import get_approval_store
from apps.agent.graph import AgentRunner, build_context

logger = get_logger("chiro.api.agent")

router = APIRouter(prefix="/agent", tags=["agent"])


class AgentMessageRequest(BaseModel):
    """One conversational turn handed to the agent."""

    message: str = Field(min_length=1, max_length=4000)
    user_id: str | None = Field(default=None, max_length=120)
    conversation_id: str | None = Field(default=None, max_length=120)
    permission_level: PermissionLevel = Field(
        default=PermissionLevel.READ,
        description="Capability requested for this turn; capped by server config.",
    )
    approved: bool = Field(
        default=False,
        description="Explicit approval for state-changing actions in this turn.",
    )

    @field_validator("permission_level", mode="before")
    @classmethod
    def _accept_level_names(cls, value: object) -> object:
        """Accept ``"execute"`` as well as the underlying integer.

        ``PermissionLevel`` is an ``IntEnum``, so Pydantic would otherwise reject
        the readable name callers actually want to send.
        """
        if isinstance(value, str):
            try:
                return PermissionLevel[value.strip().upper()]
            except KeyError as exc:
                allowed = ", ".join(level.name.lower() for level in PermissionLevel)
                raise ValueError(f"unknown permission_level; expected one of {allowed}") from exc
        return value


class AgentMessageResponse(BaseModel):
    """The result of one turn, including what the agent actually did."""

    response: str
    intent: str
    plan: list[str]
    tool_results: list[dict[str, Any]]
    pending_approval: list[dict[str, Any]]
    errors: list[str]
    metadata: dict[str, Any]


def _build_llm(settings: Settings) -> LLMProvider | None:
    """Build the configured provider; never let a bad config break the endpoint."""
    try:
        return build_llm_provider(settings)
    except LLMError as exc:
        logger.warning("agent.llm.unavailable", extra={"error": str(exc)})
        return None


def _cap_permission(requested: PermissionLevel, settings: Settings) -> PermissionLevel:
    """Clamp the requested level to the server-configured maximum."""
    try:
        ceiling = PermissionLevel[settings.agent_max_permission.upper()]
    except KeyError:
        logger.warning(
            "agent.permission.bad_config",
            extra={"value": settings.agent_max_permission},
        )
        ceiling = PermissionLevel.READ
    return requested if requested <= ceiling else ceiling


def _build_memory(session: AsyncSession, settings: Settings) -> MemoryStore | None:
    """Memory store bound to this request's session, when enabled.

    With memory disabled this returns ``None`` and the agent simply runs without
    it rather than pretending to have any (spec 34).
    """
    from infrastructure.memory.factory import build_memory_store

    return build_memory_store(session, settings=settings, source="agent")


@router.post("/message", response_model=AgentMessageResponse)
async def send_message(
    payload: AgentMessageRequest,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AgentMessageResponse:
    """Run one agent turn and report exactly what happened."""
    granted = _cap_permission(payload.permission_level, settings)

    context = build_context(
        session,
        llm=_build_llm(settings),
        memory=_build_memory(session, settings),
        approvals=get_approval_store(),
        granted=granted,
        approved=payload.approved,
        user_id=payload.user_id,
        conversation_id=payload.conversation_id,
        source="api",
    )

    state = await AgentRunner(context).run(
        payload.message,
        user_id=payload.user_id,
        conversation_id=payload.conversation_id,
        granted=granted,
        approved=payload.approved,
    )

    summary = state.to_summary()
    if state.final_response is None:  # defensive: respond always sets this
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "agent produced no response"
        )

    return AgentMessageResponse(
        response=state.final_response,
        intent=summary["intent"],
        plan=summary["plan"],
        tool_results=summary["tool_results"],
        pending_approval=summary["pending_approval"],
        errors=summary["errors"],
        metadata=summary["metadata"],
    )
