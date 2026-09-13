"""Telegram / OpenClaw channel (Phase 4).

Transport only. ERP and agent business logic never lives here (spec 21): the
adapter turns an inbound update into an agent turn and sends the reply back.
"""

from infrastructure.telegram.adapter import (
    IncomingMessage,
    TelegramAccessPolicy,
    TelegramAdapter,
)
from infrastructure.telegram.client import TelegramClient, TelegramError
from infrastructure.telegram.router import router as telegram_router

__all__ = [
    "IncomingMessage",
    "TelegramAccessPolicy",
    "TelegramAdapter",
    "TelegramClient",
    "TelegramError",
    "telegram_router",
]
