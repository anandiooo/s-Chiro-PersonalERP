"""Telegram webhook router (Phase 4).

Exposes the endpoint Telegram (or an OpenClaw runtime in front of it) posts
updates to. Two guards are applied before any work happens:

1. the optional ``X-Telegram-Bot-Api-Secret-Token`` header must match the
   configured secret when one is set (spec 25: restricted access);
2. the sending chat must be on the allow-list (enforced inside the adapter).

The endpoint always answers ``200`` for updates it chooses to ignore, so the
upstream never retries them forever.

Spec reference: sections 21, 25.
"""

from __future__ import annotations

from typing import Any

from apps.agent.approvals import get_approval_store
from core.config import Settings, get_settings
from core.logging import get_logger
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from agent.llm.errors import LLMError
from agent.llm.factory import build_llm_provider
from agent.permissions.levels import PermissionLevel
from agent.tools.registry import ToolRegistry, default_registry
from infrastructure.database.session import get_session
from infrastructure.telegram.adapter import TelegramAccessPolicy, TelegramAdapter
from infrastructure.telegram.client import TelegramClient, TelegramError

logger = get_logger("chiro.telegram.api")

router = APIRouter(prefix="/telegram", tags=["telegram"])


def _permission_from_settings(settings: Settings) -> PermissionLevel:
    try:
        return PermissionLevel[settings.telegram_default_permission.upper()]
    except KeyError:
        logger.warning(
            "telegram.permission.bad_config",
            extra={"value": settings.telegram_default_permission},
        )
        return PermissionLevel.READ


def get_registry() -> ToolRegistry:
    """Tool registry dependency (overridable in tests)."""
    return default_registry()


@router.post("/webhook", status_code=status.HTTP_200_OK)
async def telegram_webhook(
    update: dict[str, Any],
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    registry: ToolRegistry = Depends(get_registry),
    secret_token: str | None = Header(default=None, alias="X-Telegram-Bot-Api-Secret-Token"),
) -> dict[str, bool]:
    """Receive one Telegram update and run the agent on it."""
    if not settings.telegram_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "telegram channel is disabled")

    if settings.telegram_webhook_secret and secret_token != settings.telegram_webhook_secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid webhook secret")

    try:
        sender = TelegramClient(settings.telegram_bot_token)
    except TelegramError as exc:
        logger.warning("telegram.not_configured", extra={"error": str(exc)})
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    try:
        llm = build_llm_provider(settings)
    except LLMError as exc:
        logger.warning("telegram.llm_unavailable", extra={"error": str(exc)})
        llm = None

    from infrastructure.memory.factory import build_memory_store

    adapter = TelegramAdapter(
        sender=sender,
        registry=registry,
        access_policy=TelegramAccessPolicy(settings.telegram_allowed_chat_ids),
        llm=llm,
        memory=build_memory_store(session, settings=settings, source="telegram"),
        approvals=get_approval_store(),
        granted=_permission_from_settings(settings),
        require_approval=settings.telegram_require_approval,
    )
    await adapter.handle_update(session, update)
    return {"ok": True}
