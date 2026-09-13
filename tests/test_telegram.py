"""Tests for the Telegram channel adapter (Phase 4)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from apps.agent.approvals import PendingApprovalStore
from domains.finance.models import Transaction
from domains.finance.service import FinanceService
from httpx import AsyncClient
from infrastructure.telegram.adapter import (
    IncomingMessage,
    TelegramAccessPolicy,
    TelegramAdapter,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.registry import default_registry


class FakeSender:
    """Records outbound messages instead of calling the Telegram API."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send_message(self, chat_id: str, text: str) -> bool:
        self.sent.append((chat_id, text))
        return True


def _update(text: str, chat_id: int = 12345) -> dict:
    return {
        "update_id": 1,
        "message": {
            "message_id": 7,
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": 99, "username": "anand"},
            "text": text,
        },
    }


# ---- Parsing ----
def test_incoming_message_parses_supported_updates() -> None:
    message = IncomingMessage.from_update(_update("Halo"))
    assert message is not None
    assert message.chat_id == "12345"
    assert message.text == "Halo"
    assert message.sender_id == "99"
    assert message.username == "anand"


def test_incoming_message_ignores_unsupported_updates() -> None:
    assert IncomingMessage.from_update({"update_id": 1}) is None
    assert IncomingMessage.from_update({"message": {"chat": {"id": 1}}}) is None
    assert (
        IncomingMessage.from_update(
            {"message": {"chat": {"id": 1}, "photo": [{"file_id": "x"}]}}
        )
        is None
    )


# ---- Access control (spec 25: restricted Telegram access) ----
def test_access_policy_fails_closed_when_unconfigured() -> None:
    decision = TelegramAccessPolicy("").check("12345")
    assert decision.allowed is False
    assert "closed" in decision.reason

    assert TelegramAccessPolicy(None).check("12345").allowed is False


def test_access_policy_allows_only_listed_chats() -> None:
    policy = TelegramAccessPolicy(" 12345 , 67890 ")
    assert policy.check("12345").allowed is True
    assert policy.check("67890").allowed is True
    assert policy.check("999").allowed is False


# ---- End-to-end through the adapter ----
async def _adapter(session: AsyncSession, allowed: str = "12345", **kwargs):  # type: ignore[no-untyped-def]
    sender = FakeSender()
    adapter = TelegramAdapter(
        sender=sender,
        registry=kwargs.pop("registry", default_registry()),
        access_policy=TelegramAccessPolicy(allowed),
        approvals=kwargs.pop("approvals", PendingApprovalStore()),
        granted=kwargs.pop("granted", PermissionLevel.EXECUTE),
        **kwargs,
    )
    return adapter, sender


async def test_allowed_message_creates_a_transaction(db_session: AsyncSession) -> None:
    """Spec section 33 via the chat channel, in one approval-enabled turn.

    With ``require_approval=False`` the user's own message authorises routine
    actions, so the MVP path completes immediately.
    """
    await FinanceService(db_session).create_account(name="Cash")
    adapter, sender = await _adapter(db_session, require_approval=False)

    reply = await adapter.handle_update(db_session, _update("Catat makan 35 ribu"))

    assert reply is not None
    assert sender.sent and sender.sent[0][0] == "12345"
    assert "Rp35.000" in reply
    assert len((await db_session.execute(select(Transaction))).scalars().all()) == 1


async def test_approval_flow_over_two_messages(db_session: AsyncSession) -> None:
    """With approval required, the write happens on the user's "ya".

    Without this second half a channel could ask for confirmation but never
    accept it -- the write could never happen at all.
    """
    await FinanceService(db_session).create_account(name="Cash")
    adapter, sender = await _adapter(db_session)  # require_approval defaults to True

    first = await adapter.handle_update(db_session, _update("Catat makan 35 ribu"))
    assert first is not None
    assert "konfirmasi" in first.lower()
    assert (await db_session.execute(select(Transaction))).scalars().all() == []

    second = await adapter.handle_update(db_session, _update("ya"))

    assert second is not None
    assert "Rp35.000" in second
    rows = (await db_session.execute(select(Transaction))).scalars().all()
    assert len(rows) == 1
    assert rows[0].amount == Decimal("35000.00")


async def test_denial_drops_the_pending_action(db_session: AsyncSession) -> None:
    await FinanceService(db_session).create_account(name="Cash")
    adapter, _ = await _adapter(db_session)

    await adapter.handle_update(db_session, _update("Catat makan 35 ribu"))
    reply = await adapter.handle_update(db_session, _update("tidak"))

    assert reply is not None
    assert (await db_session.execute(select(Transaction))).scalars().all() == []

    # A later "ya" has nothing to approve, so still nothing is written.
    await adapter.handle_update(db_session, _update("ya"))
    assert (await db_session.execute(select(Transaction))).scalars().all() == []


async def test_pending_approval_is_per_conversation(db_session: AsyncSession) -> None:
    """One chat's "ya" must not execute another chat's pending action."""
    await FinanceService(db_session).create_account(name="Cash")
    adapter, _ = await _adapter(db_session, allowed="12345,67890")

    await adapter.handle_update(db_session, _update("Catat makan 35 ribu", chat_id=12345))
    await adapter.handle_update(db_session, _update("ya", chat_id=67890))

    assert (await db_session.execute(select(Transaction))).scalars().all() == []

    await adapter.handle_update(db_session, _update("ya", chat_id=12345))
    assert len((await db_session.execute(select(Transaction))).scalars().all()) == 1


async def test_disallowed_chat_is_silently_ignored(db_session: AsyncSession) -> None:
    await FinanceService(db_session).create_account(name="Cash")
    adapter, sender = await _adapter(db_session, allowed="99999")

    reply = await adapter.handle_update(db_session, _update("Catat makan 35 ribu"))

    assert reply is None
    assert sender.sent == []
    # Nothing was written and no error is leaked back to an unknown chat.
    assert (await db_session.execute(select(Transaction))).scalars().all() == []


async def test_write_is_held_for_approval_over_telegram(
    db_session: AsyncSession,
) -> None:
    """Chat messages are not pre-approved, so writes surface as approvals."""
    await FinanceService(db_session).create_account(name="Cash")
    adapter, sender = await _adapter(db_session)

    reply = await adapter.handle_update(db_session, _update("Catat makan 35 ribu"))

    assert reply is not None
    assert "konfirmasi" in reply.lower()
    assert (await db_session.execute(select(Transaction))).scalars().all() == []


async def test_read_only_grant_cannot_write_from_telegram(
    db_session: AsyncSession,
) -> None:
    await FinanceService(db_session).create_account(name="Cash")
    adapter, _ = await _adapter(db_session, granted=PermissionLevel.READ)

    reply = await adapter.handle_update(db_session, _update("Catat makan 35 ribu"))

    assert reply is not None
    assert (await db_session.execute(select(Transaction))).scalars().all() == []


async def test_adapter_ignores_unsupported_update(db_session: AsyncSession) -> None:
    adapter, sender = await _adapter(db_session)
    assert await adapter.handle_update(db_session, {"update_id": 5}) is None
    assert sender.sent == []


# ---- Webhook ----
async def test_webhook_is_hidden_when_disabled(client: AsyncClient) -> None:
    response = await client.post("/api/v1/telegram/webhook", json=_update("halo"))
    assert response.status_code == 404


async def test_webhook_rejects_a_wrong_secret(client: AsyncClient) -> None:
    from core.config import get_settings

    settings = get_settings()
    original_enabled, original_secret = (
        settings.telegram_enabled,
        settings.telegram_webhook_secret,
    )
    settings.telegram_enabled = True
    settings.telegram_webhook_secret = "s3cret"
    try:
        response = await client.post(
            "/api/v1/telegram/webhook",
            json=_update("halo"),
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        )
        assert response.status_code == 401
    finally:
        settings.telegram_enabled = original_enabled
        settings.telegram_webhook_secret = original_secret


async def test_webhook_returns_503_without_a_bot_token(client: AsyncClient) -> None:
    from core.config import get_settings

    settings = get_settings()
    original_enabled, original_token = (
        settings.telegram_enabled,
        settings.telegram_bot_token,
    )
    settings.telegram_enabled = True
    settings.telegram_bot_token = ""
    try:
        response = await client.post("/api/v1/telegram/webhook", json=_update("halo"))
        assert response.status_code == 503
    finally:
        settings.telegram_enabled = original_enabled
        settings.telegram_bot_token = original_token


# ---- Client ----
async def test_client_requires_a_token() -> None:
    from infrastructure.telegram.client import TelegramClient, TelegramError

    with pytest.raises(TelegramError):
        TelegramClient("")
