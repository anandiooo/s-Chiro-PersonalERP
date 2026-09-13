"""Structured logging with correlation IDs (Phase 0).

Every log record is emitted as a single JSON line and carries the current
correlation ID (request-scoped), so a request can be traced across the API,
agent, tools, and services. Secrets must never be logged.

Spec reference: sections 14, 26, 38.
"""

from __future__ import annotations

import logging
import sys
from contextvars import ContextVar
from uuid import uuid4

from pythonjsonlogger.json import JsonFormatter

# Request-scoped correlation ID. Defaults to "-" when outside a request.
_correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")


def set_correlation_id(correlation_id: str | None = None) -> str:
    """Set (or generate) the correlation ID for the current context.

    Returns the value that was set so callers can echo it back in responses.
    """
    value = correlation_id or uuid4().hex
    _correlation_id.set(value)
    return value


def get_correlation_id() -> str:
    """Return the correlation ID bound to the current context."""
    return _correlation_id.get()


class _CorrelationIdFilter(logging.Filter):
    """Inject the current correlation ID into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = get_correlation_id()
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging to emit structured JSON to stdout.

    Idempotent: repeated calls replace handlers rather than stacking them.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_CorrelationIdFilter())
    formatter = JsonFormatter(
        "%(asctime)s %(levelname)s %(name)s %(correlation_id)s %(message)s",
        rename_fields={"asctime": "timestamp", "levelname": "level"},
    )
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())


def get_logger(name: str) -> logging.Logger:
    """Return a named logger (thin wrapper for a consistent import site)."""
    return logging.getLogger(name)
